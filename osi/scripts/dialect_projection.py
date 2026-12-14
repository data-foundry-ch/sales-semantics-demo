"""Multi-dialect Ossie 0.1.1 projection helpers for dbt, Snowflake, and Power BI converters.

Canonical contracts in `osi/*.json` may declare native overrides per metric (e.g. `ANSI_SQL`,
`SNOWFLAKE`, `DAX`). Consumer projections filter dialects down to what each target parser accepts
while preserving native overrides where supported.
"""
from __future__ import annotations

import copy
from typing import Any

# Ossie 0.1.1 dialects accepted by dbt 1.12's strict OSIDialect Pydantic enum.
DBT_SUPPORTED_DIALECTS = ("ANSI_SQL", "SNOWFLAKE", "MDX", "TABLEAU", "DATABRICKS")
SNOWFLAKE_DIALECT_PREFERENCE = ("SNOWFLAKE", "ANSI_SQL")
SQL_EXPORT_DIALECTS = ("ANSI_SQL", "SNOWFLAKE")


def _filter_expression(expr: dict[str, Any], allowed: tuple[str, ...], *, pick_first_preferred: bool = False) -> dict[str, Any]:
    dialects = list(expr.get("dialects") or [])
    if pick_first_preferred:
        for pref in allowed:
            for entry in dialects:
                if str(entry.get("dialect", "")).upper() == pref and entry.get("expression"):
                    return {"dialects": [{"dialect": pref, "expression": entry["expression"]}]}
        return {"dialects": dialects}

    allowed_set = set(allowed)
    kept = [entry for entry in dialects if str(entry.get("dialect", "")).upper() in allowed_set]
    return {"dialects": kept or dialects}


def project_for_consumer(document: dict[str, Any], consumer: str) -> dict[str, Any]:
    """Return a deep-copied Ossie 0.1.1 document projected for `dbt`, `snowflake`, or `powerbi_export`."""
    doc = copy.deepcopy(document)
    if consumer == "dbt":
        allowed = DBT_SUPPORTED_DIALECTS
        pick_one = False
    elif consumer == "snowflake":
        allowed = SNOWFLAKE_DIALECT_PREFERENCE
        pick_one = True
    elif consumer == "powerbi_export":
        allowed = SQL_EXPORT_DIALECTS
        pick_one = False
    else:
        raise ValueError(f"Unsupported consumer projection: {consumer!r}")

    used_dialects: list[str] = []

    def _record(expr_obj: dict[str, Any]) -> None:
        for d in expr_obj.get("dialects") or []:
            name = str(d.get("dialect", "")).upper()
            if name and name not in used_dialects:
                used_dialects.append(name)

    for model in doc.get("semantic_model") or []:
        for ds in model.get("datasets") or []:
            for field in ds.get("fields") or []:
                if isinstance(field.get("expression"), dict):
                    field["expression"] = _filter_expression(
                        field["expression"], allowed, pick_first_preferred=pick_one
                    )
                    _record(field["expression"])
        for metric in model.get("metrics") or []:
            if isinstance(metric.get("expression"), dict):
                metric["expression"] = _filter_expression(
                    metric["expression"], allowed, pick_first_preferred=pick_one
                )
                _record(metric["expression"])

    if used_dialects:
        doc["dialects"] = used_dialects
    elif isinstance(doc.get("dialects"), list):
        doc["dialects"] = [d for d in doc["dialects"] if str(d).upper() in set(allowed)] or ["ANSI_SQL"]

    return doc


def extract_dax_overrides(document: dict[str, Any]) -> dict[str, str]:
    """Return `{metric_name: dax_expression}` for metrics with an explicit `DAX` dialect override."""
    overrides: dict[str, str] = {}
    for model in document.get("semantic_model") or []:
        for metric in model.get("metrics") or []:
            name = metric.get("name")
            if not name:
                continue
            for entry in (metric.get("expression") or {}).get("dialects") or []:
                if str(entry.get("dialect", "")).upper() == "DAX" and entry.get("expression"):
                    overrides[str(name)] = str(entry["expression"]).strip()
                    break
    return overrides
