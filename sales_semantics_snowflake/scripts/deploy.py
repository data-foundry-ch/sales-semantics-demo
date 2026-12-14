"""Deploy Apache Ossie 0.1.1 semantic views to Snowflake via SYSTEM$CREATE_SEMANTIC_VIEW_FROM_OSSIE_YAML."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

import snowflake.connector
import yaml

from snowflake_conn import (
    DEFAULT_CONFIG_PATH,
    REPO_ROOT,
    connection_settings,
    load_view_manifest,
    target_schema_for,
)

OSI_SCRIPTS = REPO_ROOT / "osi" / "scripts"
if OSI_SCRIPTS.is_dir() and str(OSI_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(OSI_SCRIPTS))
from dialect_projection import project_for_consumer


def _prepare_payload(
    document: dict,
    view_name: str,
    target_schema: str,
    rebind_target: bool,
) -> str:
    if document.get("version") != "0.1.1":
        raise SystemExit(
            f"{view_name}: Snowflake semantic view deployment requires Ossie 0.1.1."
        )
    document = project_for_consumer(document, "snowflake")
    models = document.get("semantic_model")
    if not isinstance(models, list) or len(models) != 1:
        raise SystemExit(f"{view_name}: expected a single semantic_model entry.")

    models[0]["name"] = view_name
    expected_prefix = target_schema + "."
    for dataset in models[0].get("datasets", []):
        raw_source = dataset.get("source", "").replace('"', "")
        parts = raw_source.split(".")
        if len(parts) != 3:
            raise SystemExit(
                f"{view_name}: dataset {dataset.get('name')!r} has non-qualified source {raw_source!r}"
            )
        if rebind_target:
            dataset["source"] = f"{target_schema}.{parts[2]}"
        elif not raw_source.upper().startswith(expected_prefix):
            raise SystemExit(
                f"{view_name}: unexpected dataset source {raw_source!r}; expected prefix {expected_prefix} "
                f"(pass --rebind-target to rebind sources to {target_schema})."
            )

    return json.dumps(document, ensure_ascii=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument(
        "--view",
        default=None,
        help="Deploy only a single named semantic view from config/semantic_views.yml",
    )
    parser.add_argument(
        "--rebind-target",
        action="store_true",
        help="Rebind dataset source db.schema to the target SNOWFLAKE_DATABASE/SNOWFLAKE_SCHEMA",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and prepare payloads without calling Snowflake",
    )
    args = parser.parse_args()

    views = load_view_manifest(args.config)
    if args.view:
        views = [v for v in views if v["name"].upper() == args.view.upper()]
        if not views:
            raise SystemExit(f"Semantic view {args.view!r} not found in {args.config}")

    cfg = connection_settings()
    prepared: list[tuple[str, str, str]] = []
    for entry in views:
        view_name = entry["name"].upper()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", view_name):
            raise SystemExit(f"Invalid view identifier: {view_name!r}")
        schema = target_schema_for(cfg, entry)
        doc_path = REPO_ROOT / entry["osi_document"]
        document = yaml.safe_load(doc_path.read_text(encoding="utf8"))
        payload = _prepare_payload(document, view_name, schema, args.rebind_target)
        prepared.append((schema, view_name, payload))

    if args.dry_run:
        for schema, view_name, _ in prepared:
            print(f"[DRY-RUN] Ready to deploy {schema}.{view_name}")
        return 0

    with snowflake.connector.connect(**cfg) as conn, conn.cursor() as cur:
        for schema, view_name, payload in prepared:
            cur.execute(
                "CALL SYSTEM$CREATE_SEMANTIC_VIEW_FROM_OSSIE_YAML(%s, %s)",
                (schema, payload),
            )
            status = cur.fetchone()[0]
            print(f"{schema}.{view_name}: {status}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
