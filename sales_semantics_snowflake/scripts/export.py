"""Export deployed Snowflake Semantic View back to Ossie YAML in proposals/ for drift review."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

import snowflake.connector

from snowflake_conn import (
    DEFAULT_CONFIG_PATH,
    PACKAGE_ROOT,
    connection_settings,
    load_view_manifest,
    target_schema_for,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--view", default="SV_SALES")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite an existing proposal file instead of failing",
    )
    args = parser.parse_args()

    views = load_view_manifest(args.config)
    entry = next((v for v in views if v["name"].upper() == args.view.upper()), None)
    if entry is None:
        raise SystemExit(f"Semantic view {args.view!r} not found in {args.config}")

    cfg = connection_settings()
    schema = target_schema_for(cfg, entry)
    view_name = entry["name"].upper()

    with snowflake.connector.connect(**cfg) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT SYSTEM$READ_OSSIE_YAML_FROM_SEMANTIC_VIEW(%s)",
            (f"{schema}.{view_name}",),
        )
        payload = cur.fetchone()[0]

    output = PACKAGE_ROOT / "proposals" / f"{view_name.lower()}_snowflake.yaml"
    output.parent.mkdir(exist_ok=True)
    mode = "w" if args.overwrite else "x"
    with output.open(mode, encoding="utf8") as f:
        f.write(payload.rstrip() + "\n")
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
