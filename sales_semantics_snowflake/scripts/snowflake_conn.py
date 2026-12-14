"""Snowflake connection & config loader for CI/CD and local Snowflake semantic runs."""
from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Any

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_ROOT.parent
DEFAULT_CONFIG_PATH = PACKAGE_ROOT / "config" / "semantic_views.yml"

DEFAULTS = {
    "database": "SALES_ANALYTICS",
    "schema": "SALES_DEMO",
    "authenticator": "programmatic_access_token",
}
REQUIRED_FIELDS = ("account", "user", "role", "warehouse", "database", "schema", "authenticator")
OPTIONAL_FIELDS = ("token", "private_key", "private_key_path", "private_key_passphrase")


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def _load_local_yaml() -> dict[str, Any]:
    for candidate in (
        PACKAGE_ROOT / "connections.yaml",
        REPO_ROOT / "sales_semantics_dbt" / "connections.yaml",
    ):
        if candidate.exists():
            data = yaml.safe_load(candidate.read_text(encoding="utf8")) or {}
            if isinstance(data.get("snowflake"), dict):
                return data["snowflake"]
    return {}


def _load_local_dotenv() -> dict[str, str]:
    merged: dict[str, str] = {}
    for candidate in (
        REPO_ROOT / "sales_semantics_dbt" / ".env",
        PACKAGE_ROOT / ".env",
        REPO_ROOT / ".env",
    ):
        merged.update(load_dotenv(candidate))
    return merged


def _load_private_key_der(pem_text: str, passphrase: str | None) -> bytes:
    from cryptography.hazmat.primitives import serialization

    pwd = passphrase.encode("utf8") if passphrase else None
    key = serialization.load_pem_private_key(pem_text.encode("utf8"), password=pwd)
    return key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


def connection_settings() -> dict[str, Any]:
    """Build snowflake.connector.connect kwargs from env vars (CI/CD) or local dev files."""
    in_ci = os.environ.get("CI", "").lower() == "true"
    dotenv = {} if in_ci else _load_local_dotenv()
    local_cfg = {} if in_ci else _load_local_yaml()

    def get_value(field: str, default: str | None = None) -> str | None:
        env_key = "SNOWFLAKE_" + field.upper()
        for source in (os.environ, dotenv):
            if source.get(env_key):
                return source[env_key]
        return local_cfg.get(field, default)

    result: dict[str, Any] = {}
    for field in REQUIRED_FIELDS:
        val = get_value(field, DEFAULTS.get(field))
        if not isinstance(val, str) or not val or val.startswith("YOUR_"):
            raise SystemExit(
                f"Missing required Snowflake setting SNOWFLAKE_{field.upper()}."
            )
        result[field] = val

    for field in OPTIONAL_FIELDS:
        val = get_value(field)
        if val:
            if not isinstance(val, str) or val.startswith("YOUR_"):
                raise SystemExit(f"Invalid placeholder for SNOWFLAKE_{field.upper()}.")
            result[field] = val

    for ident_field in ("database", "schema"):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", result[ident_field]):
            raise SystemExit(f"{ident_field} must be a simple unquoted Snowflake identifier.")

    auth = result["authenticator"].lower()
    if auth == "programmatic_access_token" and "token" not in result:
        raise SystemExit(
            "SNOWFLAKE_TOKEN is required when SNOWFLAKE_AUTHENTICATOR=programmatic_access_token."
        )

    # Support RSA key-pair auth cleanly in CI/CD via SNOWFLAKE_PRIVATE_KEY or SNOWFLAKE_PRIVATE_KEY_PATH.
    pem_text = result.pop("private_key", None)
    key_path = result.pop("private_key_path", None)
    passphrase = result.pop("private_key_passphrase", None)
    if key_path and not pem_text:
        pem_text = Path(key_path).read_text(encoding="utf8")
    if pem_text:
        result["private_key"] = _load_private_key_der(pem_text, passphrase)
        if auth == "programmatic_access_token" and "token" not in result:
            result["authenticator"] = "snowflake_jwt"

    return result


def load_view_manifest(config_path: Path | None = None) -> list[dict[str, Any]]:
    path = config_path or DEFAULT_CONFIG_PATH
    data = yaml.safe_load(path.read_text(encoding="utf8")) or {}
    views = data.get("semantic_views")
    if not isinstance(views, list) or not views:
        raise SystemExit(f"No semantic_views configured in {path}")
    return views


def target_schema_for(cfg: dict[str, Any], view_entry: dict[str, Any]) -> str:
    suffix = view_entry.get("schema_suffix", "_GOLD")
    return f"{cfg['database']}.{cfg['schema']}{suffix}".upper()
