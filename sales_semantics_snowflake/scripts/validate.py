"""Offline validator for Snowflake Semantic View config and Apache Ossie 0.1.1 contracts.

Runs in GitHub Actions PR checks without requiring Snowflake credentials.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

import yaml

from snowflake_conn import DEFAULT_CONFIG_PATH, REPO_ROOT, load_view_manifest

SUPPORTED_VERSIONS = {"0.1.1"}


def validate_all(config_path: Path) -> int:
    views = load_view_manifest(config_path)
    errors: list[str] = []

    for entry in views:
        view_name = entry.get("name", "")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", view_name):
            errors.append(f"Invalid semantic view identifier: {view_name!r}")
            continue

        rel_doc = entry.get("osi_document")
        if not rel_doc:
            errors.append(f"{view_name}: missing osi_document path")
            continue

        doc_path = REPO_ROOT / rel_doc
        if not doc_path.exists():
            errors.append(f"{view_name}: Ossie document not found at {doc_path}")
            continue

        document = yaml.safe_load(doc_path.read_text(encoding="utf8")) or {}
        version = document.get("version")
        if version not in SUPPORTED_VERSIONS:
            errors.append(
                f"{view_name}: unsupported Ossie version {version!r}; expected one of {sorted(SUPPORTED_VERSIONS)}"
            )

        models = document.get("semantic_model")
        if not isinstance(models, list) or len(models) != 1:
            errors.append(f"{view_name}: expected exactly 1 semantic_model entry in {rel_doc}")
            continue

        model = models[0]
        datasets = model.get("datasets") or []
        metrics = model.get("metrics") or []
        relationships = model.get("relationships") or []
        if not datasets:
            errors.append(f"{view_name}: no datasets declared in {rel_doc}")
        if not metrics:
            errors.append(f"{view_name}: no metrics declared in {rel_doc}")

        dataset_names: set[str] = set()
        for ds in datasets:
            ds_name = ds.get("name")
            source = ds.get("source", "")
            if not ds_name:
                errors.append(f"{view_name}: dataset missing name")
            else:
                dataset_names.add(ds_name)
            if len(source.split(".")) != 3:
                errors.append(
                    f"{view_name}: dataset {ds_name!r} source {source!r} must be db.schema.table"
                )
            for field in ds.get("fields") or []:
                dialects = (field.get("expression") or {}).get("dialects") or []
                if not any(d.get("dialect") in ("ANSI_SQL", "SNOWFLAKE") for d in dialects):
                    errors.append(
                        f"{view_name}: field {ds_name}.{field.get('name')} has no ANSI_SQL/SNOWFLAKE expression"
                    )

        for rel in relationships:
            if rel.get("from") not in dataset_names or rel.get("to") not in dataset_names:
                errors.append(
                    f"{view_name}: relationship {rel.get('name')!r} references unknown dataset"
                )

        for metric in metrics:
            dialects = (metric.get("expression") or {}).get("dialects") or []
            if not any(d.get("dialect") in ("ANSI_SQL", "SNOWFLAKE") for d in dialects):
                errors.append(
                    f"{view_name}: metric {metric.get('name')!r} has no ANSI_SQL/SNOWFLAKE expression"
                )

        if not errors:
            print(
                f"[OK] {view_name} ({rel_doc}): Ossie {version}, "
                f"{len(datasets)} datasets, {len(relationships)} relationships, {len(metrics)} metrics"
            )

    if errors:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    args = parser.parse_args()
    return validate_all(args.config)


if __name__ == "__main__":
    sys.exit(main())
