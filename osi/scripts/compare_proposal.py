"""Compare an imported consumer Ossie proposal against the canonical osi/sales.json contract.

Used by bidirectional CI/CD (`.github/workflows/osi-import-proposals.yml`) and local drift checks.
Exits 0 when no semantic drift is found, or 2 when drift is detected and `--fail-on-drift` is set.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CANONICAL = REPO_ROOT / "osi" / "sales.json"


def _load_doc(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf8")) or {}
    models = data.get("semantic_model")
    if isinstance(models, list) and models:
        model = models[0]
    elif isinstance(models, dict):
        model = models
    else:
        raise SystemExit(f"{path}: expected 'semantic_model' entry in Ossie document")
    return {"version": str(data.get("version", "unknown")), "model": model}


def _norm_ident(name: str) -> str:
    return name.strip().lower()


def _norm_expr(expr: str, *, source_type: str = "generic") -> str:
    # Collapse whitespace, normalize spacing around punctuation/operators, lowercase.
    text = re.sub(r"\s+", " ", expr.strip()).lower()
    text = re.sub(r"\s*([(),/+\-*])\s*", r"\1", text)
    if source_type == "dbt":
        # dbt 1.12's msi_to_osi double-wraps fallback filtered aggregations like sum(sum(case when ...)).
        text = re.sub(r"^(sum|avg|min|max|count)\(\1\((.*)\)\)$", r"\1(\2)", text)
    # Strip redundant single-call wrapping parens such as (sum(x))/(count(distinct y)) -> sum(x)/count(distinct y)
    text = re.sub(r"(?<![a-z0-9_])\(([a-z_][a-z0-9_]*\([^()]*\))\)", r"\1", text)
    return text


def _primary_expr(
    item: dict[str, Any],
    preferred: tuple[str, ...] = ("ANSI_SQL", "OSSIE_SQL_2026", "SNOWFLAKE", "DAX"),
) -> tuple[str, str]:
    """Return (dialect, expression) according to the requested dialect preference order."""
    dialects = (item.get("expression") or {}).get("dialects") or []
    for pref in preferred:
        for entry in dialects:
            if str(entry.get("dialect", "")).upper() == pref and entry.get("expression"):
                return pref, str(entry["expression"])
    if dialects:
        first = dialects[0]
        return str(first.get("dialect", "UNKNOWN")), str(first.get("expression", ""))
    return "NONE", ""


def _dialect_map(item: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    for entry in (item.get("expression") or {}).get("dialects") or []:
        name = str(entry.get("dialect", "")).upper()
        if name and entry.get("expression"):
            result[name] = str(entry["expression"])
    return result


def _metric_pair_for_source(
    c_item: dict[str, Any],
    p_item: dict[str, Any],
    source_type: str,
) -> tuple[tuple[str, str], tuple[str, str]]:
    """Select comparable (dialect, expression) pairs from canonical vs proposal for the given consumer."""
    if source_type == "snowflake":
        pref = ("SNOWFLAKE", "ANSI_SQL", "OSSIE_SQL_2026")
        return _primary_expr(c_item, pref), _primary_expr(p_item, pref)
    if source_type == "dbt":
        pref = ("ANSI_SQL", "SNOWFLAKE", "OSSIE_SQL_2026")
        return _primary_expr(c_item, pref), _primary_expr(p_item, pref)
    if source_type == "powerbi":
        c_map = _dialect_map(c_item)
        p_map = _dialect_map(p_item)
        if "DAX" in c_map and "DAX" in p_map:
            return ("DAX", c_map["DAX"]), ("DAX", p_map["DAX"])
        pref = ("ANSI_SQL", "OSSIE_SQL_2026", "SNOWFLAKE", "DAX")
        return _primary_expr(c_item, pref), _primary_expr(p_item, pref)
    return _primary_expr(c_item), _primary_expr(p_item)


def _rel_signature(rel: dict[str, Any]) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    return (
        _norm_ident(str(rel.get("from", ""))),
        _norm_ident(str(rel.get("to", ""))),
        tuple(_norm_ident(c) for c in (rel.get("from_columns") or [])),
        tuple(_norm_ident(c) for c in (rel.get("to_columns") or [])),
    )


def _display_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return resolved.as_posix()


def compare(
    canonical_path: Path,
    proposal_path: Path,
    source_label: str,
    *,
    source_type: str = "generic",
) -> tuple[bool, str]:
    canon = _load_doc(canonical_path)
    prop = _load_doc(proposal_path)
    cm = canon["model"]
    pm = prop["model"]

    findings: list[str] = []

    # 1. Datasets & fields
    c_datasets = {_norm_ident(d["name"]): d for d in (cm.get("datasets") or []) if d.get("name")}
    p_datasets = {_norm_ident(d["name"]): d for d in (pm.get("datasets") or []) if d.get("name")}

    added_ds = sorted(set(p_datasets) - set(c_datasets))
    removed_ds = sorted(set(c_datasets) - set(p_datasets))
    if added_ds:
        findings.append(f"- **Datasets added in {source_label}:** `{'`, `'.join(added_ds)}`")
    if removed_ds:
        findings.append(f"- **Datasets missing from {source_label}:** `{'`, `'.join(removed_ds)}`")

    for ds_key in sorted(set(c_datasets) & set(p_datasets)):
        c_fields = {_norm_ident(f["name"]) for f in (c_datasets[ds_key].get("fields") or []) if f.get("name")}
        p_fields = {_norm_ident(f["name"]) for f in (p_datasets[ds_key].get("fields") or []) if f.get("name")}
        added_f = sorted(p_fields - c_fields)
        removed_f = sorted(c_fields - p_fields)
        if added_f:
            findings.append(f"- **Fields added on `{ds_key}`:** `{'`, `'.join(added_f)}`")
        if removed_f:
            findings.append(f"- **Fields missing on `{ds_key}`:** `{'`, `'.join(removed_f)}`")

    # 2. Relationships (compare by join signature so naming differences don't cause false drift)
    c_rels = {_rel_signature(r) for r in (cm.get("relationships") or [])}
    p_rels = {_rel_signature(r) for r in (pm.get("relationships") or [])}
    for sig in sorted(p_rels - c_rels):
        findings.append(f"- **Relationship added:** `{sig[0]}({','.join(sig[2])}) -> {sig[1]}({','.join(sig[3])})`")
    for sig in sorted(c_rels - p_rels):
        findings.append(f"- **Relationship missing:** `{sig[0]}({','.join(sig[2])}) -> {sig[1]}({','.join(sig[3])})`")

    # 3. Metrics
    c_metrics = {_norm_ident(m["name"]): m for m in (cm.get("metrics") or []) if m.get("name")}
    p_metrics = {_norm_ident(m["name"]): m for m in (pm.get("metrics") or []) if m.get("name")}

    if source_type == "dbt":
        # dbt 1.12's OSIToMSIConverter synthesizes <ratio>_numerator and <ratio>_denominator helpers.
        synthetic = {
            f"{base}_{suffix}"
            for base in c_metrics
            for suffix in ("numerator", "denominator")
        }
        p_metrics = {k: v for k, v in p_metrics.items() if k not in synthetic}

    for m_key in sorted(set(p_metrics) - set(c_metrics)):
        dialect, expr = _primary_expr(p_metrics[m_key])
        findings.append(f"- **Metric added:** `{m_key}` (`{dialect}`: `{expr}`)")
    for m_key in sorted(set(c_metrics) - set(p_metrics)):
        findings.append(f"- **Metric missing:** `{m_key}`")

    for m_key in sorted(set(c_metrics) & set(p_metrics)):
        (c_dialect, c_expr), (p_dialect, p_expr) = _metric_pair_for_source(
            c_metrics[m_key], p_metrics[m_key], source_type
        )
        if _norm_expr(c_expr, source_type=source_type) != _norm_expr(p_expr, source_type=source_type):
            findings.append(
                f"- **Metric expression differs on `{m_key}`:** "
                f"canonical (`{c_dialect}`: `{c_expr}`) vs proposal (`{p_dialect}`: `{p_expr}`)"
            )

    has_drift = bool(findings)
    lines = [
        f"## Ossie Import Drift Report — {source_label}",
        "",
        f"- **Canonical contract:** `{_display_path(canonical_path)}` (Ossie `{canon['version']}`)",
        f"- **Imported proposal:** `{_display_path(proposal_path)}` (Ossie `{prop['version']}`)",
        f"- **Status:** {'**DRIFT DETECTED**' if has_drift else '**IN SYNC (no semantic drift)**'}",
    ]
    if canon["version"] != prop["version"]:
        lines.append(
            f"- **Version note:** Proposal uses Ossie `{prop['version']}` while canonical contract targets "
            f"`{canon['version']}` (required by dbt 1.12 and Snowflake `SYSTEM$CREATE_SEMANTIC_VIEW_FROM_OSSIE_YAML`). "
            "Review and fold approved semantic changes into `osi/sales.json` manually rather than replacing the file verbatim."
        )
    lines.append("")
    if findings:
        lines.append("### Detected Differences")
        lines.extend(findings)
    else:
        lines.append("All datasets, fields, relationships, and metrics match the canonical Ossie contract.")
    lines.append("")
    return has_drift, "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--canonical", type=Path, default=DEFAULT_CANONICAL)
    parser.add_argument("--proposal", type=Path, required=True)
    parser.add_argument("--source-label", default="Consumer")
    parser.add_argument(
        "--source-type",
        choices=("generic", "snowflake", "powerbi", "dbt"),
        default="generic",
    )
    parser.add_argument("--markdown-out", type=Path, default=None)
    parser.add_argument("--fail-on-drift", action="store_true")
    args = parser.parse_args()

    has_drift, report_md = compare(
        args.canonical,
        args.proposal,
        args.source_label,
        source_type=args.source_type,
    )
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(report_md, encoding="utf8")

    print(report_md)
    print("DRIFT_DETECTED" if has_drift else "NO_DRIFT")
    if has_drift and args.fail_on_drift:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
