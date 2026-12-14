"""Sync and validate the Power BI PBIP semantic model against osi/sales.json.

Uses the official Apache Ossie Microsoft converter (`ossie-microsoft` from
https://github.com/apache/ossie-converters) with Snowflake Import source bindings.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PACKAGE_ROOT.parent
DEFAULT_OSI_DOC = REPO_ROOT / "osi" / "sales.json"
DEFAULT_BINDINGS = PACKAGE_ROOT / "config" / "source_bindings.yml"
DEFAULT_SEMANTIC_MODEL = PACKAGE_ROOT / "SalesSemantics.SemanticModel"
DEFAULT_PBIP = PACKAGE_ROOT / "SalesSemantics.pbip"
DEFAULT_REPORT_DIR = PACKAGE_ROOT / "reports"


def _find_ossie_microsoft(converter_dir: Path | None) -> list[str]:
    """Locate `ossie-microsoft` on PATH or inside a local apache/ossie-converters checkout."""
    direct = shutil.which("ossie-microsoft")
    if direct:
        return [direct]

    candidates = []
    if converter_dir:
        candidates.append(converter_dir)
    if env_dir := os.environ.get("OSSIE_CONVERTERS_DIR"):
        candidates.append(Path(env_dir))
    candidates.append(PACKAGE_ROOT / ".tools" / "ossie-converters" / "microsoft")

    for base in candidates:
        ms_dir = base / "microsoft" if (base / "microsoft" / "pyproject.toml").exists() else base
        if (ms_dir / "pyproject.toml").exists():
            uv = shutil.which("uv")
            if uv:
                return [uv, "run", "--project", str(ms_dir), "ossie-microsoft"]
            venv_bin = ms_dir / ".venv" / ("Scripts" if os.name == "nt" else "bin") / (
                "ossie-microsoft.exe" if os.name == "nt" else "ossie-microsoft"
            )
            if venv_bin.exists():
                return [str(venv_bin)]

    raise SystemExit(
        "Could not find `ossie-microsoft`. Install apache/ossie-converters (see sales_semantics_powerbi/README.md) "
        "or pass --converter-dir / set OSSIE_CONVERTERS_DIR."
    )


def _load_osi(osi_path: Path) -> dict[str, Any]:
    doc = yaml.safe_load(osi_path.read_text(encoding="utf8")) or {}
    models = doc.get("semantic_model")
    if doc.get("version") != "0.1.1" or not isinstance(models, list) or len(models) != 1:
        raise SystemExit(f"{osi_path}: expected Ossie 0.1.1 document with 1 semantic_model entry.")
    return models[0]


def cmd_validate(
    osi_path: Path,
    bindings_path: Path,
    sm_dir: Path,
    pbip_path: Path,
    *,
    pre_export: bool = False,
) -> int:
    """Offline structural check: bindings, PBIP/PBIR links, and (optionally) TMDL coverage of Ossie contract."""
    errors: list[str] = []
    model = _load_osi(osi_path)
    bindings = yaml.safe_load(bindings_path.read_text(encoding="utf8")) or {}

    # 1. Every Ossie dataset has a complete Snowflake Import binding.
    required_binding_keys = ("server", "warehouse", "database", "schema", "table")
    datasets = model.get("datasets") or []
    for ds in datasets:
        name = ds["name"]
        entry = bindings.get(name)
        if not isinstance(entry, dict):
            errors.append(f"Missing source binding for Ossie dataset {name!r} in {bindings_path}")
            continue
        for key in required_binding_keys:
            if not entry.get(key):
                errors.append(f"Source binding {name!r} missing required key {key!r}")

    # 2. PBIP & PBIR JSON files parse cleanly and point to the local SemanticModel via byPath.
    json_files = [
        pbip_path,
        PACKAGE_ROOT / "SalesSemantics.Report" / "definition.pbir",
        PACKAGE_ROOT / "SalesSemantics.Report" / "definition" / "version.json",
        PACKAGE_ROOT / "SalesSemantics.Report" / "definition" / "report.json",
        PACKAGE_ROOT / "SalesSemantics.Report" / "definition" / "pages" / "pages.json",
        sm_dir / "definition.pbism",
    ]
    for json_file in json_files:
        if not json_file.exists():
            errors.append(f"Missing required Power BI project file: {json_file}")
        else:
            try:
                json.loads(json_file.read_text(encoding="utf8"))
            except json.JSONDecodeError as exc:
                errors.append(f"Invalid JSON in {json_file}: {exc}")

    pbir_path = PACKAGE_ROOT / "SalesSemantics.Report" / "definition.pbir"
    if pbir_path.exists():
        pbir = json.loads(pbir_path.read_text(encoding="utf8"))
        by_path = ((pbir.get("datasetReference") or {}).get("byPath") or {}).get("path")
        expected_by_path = f"../{DEFAULT_SEMANTIC_MODEL.name}"
        if by_path != expected_by_path:
            errors.append(f"definition.pbir byPath is {by_path!r}; expected {expected_by_path!r}")

    # 3. Split TMDL tables, relationships, and measures cover the Ossie contract (skipped in --pre-export mode).
    if not pre_export:
        tmdl_dir = sm_dir / "definition"
        tables_dir = tmdl_dir / "tables"
        all_tmdl_text = ""
        for ds in datasets:
            table_file = tables_dir / f"{ds['name']}.tmdl"
            if not table_file.exists():
                errors.append(f"Missing TMDL table file for Ossie dataset {ds['name']!r}: {table_file}")
            else:
                all_tmdl_text += "\n" + table_file.read_text(encoding="utf8")

        rel_file = tmdl_dir / "relationships.tmdl"
        rel_text = rel_file.read_text(encoding="utf8") if rel_file.exists() else ""
        for rel in model.get("relationships") or []:
            if f"relationship {rel['name']}" not in rel_text and f"fromColumn: {rel['from']}.{rel['from_columns'][0]}" not in rel_text:
                errors.append(f"Missing relationship {rel['name']!r} in {rel_file}")

        measure_names = set(re.findall(r"^\s*measure\s+'?([A-Za-z_][A-Za-z0-9_]*)'?\s*=", all_tmdl_text, re.M))
        for metric in model.get("metrics") or []:
            if metric["name"] not in measure_names:
                errors.append(f"Missing DAX measure for Ossie metric {metric['name']!r} in {tables_dir}")

    if errors:
        for err in errors:
            print(f"[ERROR] {err}", file=sys.stderr)
        return 1

    scope = "pre-export bindings & PBIP/PBIR" if pre_export else "PBIP & split TMDL"
    print(
        f"[OK] {scope} validated against {osi_path.name} ({sm_dir.name}): "
        f"{len(datasets)} Snowflake-bound tables, {len(model.get('relationships') or [])} relationships, "
        f"{len(model.get('metrics') or [])} metrics."
    )
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    cmd = _find_ossie_microsoft(args.converter_dir)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(["export"])
    if args.strict:
        cmd.append("--strict")
    cmd.extend(
        [
            "-i",
            str(args.osi),
            "--source-bindings",
            str(args.bindings),
            "--report",
            str(args.report),
        ]
    )
    if args.bim:
        out_bim = args.output or (DEFAULT_REPORT_DIR / "model.bim")
        out_bim.parent.mkdir(parents=True, exist_ok=True)
        cmd.extend(["-o", str(out_bim)])
    else:
        target = args.output or DEFAULT_SEMANTIC_MODEL
        cmd.extend(["--pbip", str(target), "--force"])

    print("Running:", " ".join(cmd))
    proc = subprocess.run(cmd, check=False)
    if args.report.exists():
        report = json.loads(args.report.read_text(encoding="utf8"))
        warnings = report.get("warnings") or []
        entries = report.get("entries") or []
        placeholders = [e for e in entries if e.get("status") == "placeholder"]
        print(
            f"Conversion report ({args.report}): completed={report.get('completed')}, "
            f"entries={len(entries)}, placeholders={len(placeholders)}, warnings={len(warnings)}"
        )
    return proc.returncode


def cmd_import(args: argparse.Namespace) -> int:
    cmd = _find_ossie_microsoft(args.converter_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(
        [
            "import",
            "-i",
            str(args.pbip),
            "-o",
            str(args.output),
            "--report",
            str(args.report),
        ]
    )
    if args.translate_dax:
        cmd.append("--translate-dax")
    print("Running:", " ".join(cmd))
    return subprocess.run(cmd, check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--osi", type=Path, default=DEFAULT_OSI_DOC)
    parser.add_argument("--bindings", type=Path, default=DEFAULT_BINDINGS)
    parser.add_argument("--converter-dir", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    val = sub.add_parser("validate", help="Offline validation of source bindings, PBIP/PBIR, and TMDL coverage")
    val.add_argument(
        "--pre-export",
        action="store_true",
        help="Validate Ossie contract, bindings, and PBIP/PBIR links without requiring committed TMDL to match new metrics yet",
    )
    val.add_argument(
        "--semantic-model",
        type=Path,
        default=DEFAULT_SEMANTIC_MODEL,
        help="SemanticModel folder to validate (e.g. a freshly exported folder in CI)",
    )

    exp = sub.add_parser("export", help="Run official ossie-microsoft export into PBIP split TMDL (or model.bim)")
    exp.add_argument("--bim", action="store_true", help="Export TMSL model.bim instead of split TMDL (no .NET/TOM needed)")
    exp.add_argument("--strict", action="store_true", help="Fail on any non-lossless conversion warning")
    exp.add_argument("--output", type=Path, default=None, help="Override output .SemanticModel folder or model.bim path")
    exp.add_argument("--report", type=Path, default=DEFAULT_REPORT_DIR / "conversion_report.json")

    imp = sub.add_parser("import", help="Import PBIP changes back into an Ossie proposal YAML")
    imp.add_argument("--pbip", type=Path, default=DEFAULT_PBIP)
    imp.add_argument("--output", type=Path, default=DEFAULT_REPORT_DIR / "sales_powerbi_proposal.yaml")
    imp.add_argument("--report", type=Path, default=DEFAULT_REPORT_DIR / "import_report.json")
    imp.add_argument("--translate-dax", action="store_true", help="Translate supported DAX measures to OSSIE_SQL_2026")

    args = parser.parse_args()
    if args.command == "validate":
        return cmd_validate(
            args.osi,
            args.bindings,
            args.semantic_model,
            DEFAULT_PBIP,
            pre_export=args.pre_export,
        )
    if args.command == "export":
        return cmd_export(args)
    return cmd_import(args)


if __name__ == "__main__":
    sys.exit(main())
