"""Post-deploy reconciliation: verify Snowflake Semantic View metrics match gold fact/dimension tables.

Dynamically reads datasets, relationships, and metric expressions from the canonical Apache Ossie
contract configured in config/semantic_views.yml so metric additions, renames, and formula edits
reconcile automatically without hardcoded SQL.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
from pathlib import Path
import sys
from typing import Any

import snowflake.connector
import yaml

from snowflake_conn import (
    DEFAULT_CONFIG_PATH,
    REPO_ROOT,
    connection_settings,
    load_view_manifest,
    target_schema_for,
)


def _metric_sql(metric: dict[str, Any]) -> str:
    dialects = (metric.get("expression") or {}).get("dialects") or []
    for preferred in ("SNOWFLAKE", "ANSI_SQL"):
        for entry in dialects:
            if str(entry.get("dialect", "")).upper() == preferred and entry.get("expression"):
                return str(entry["expression"])
    raise SystemExit(f"Metric {metric.get('name')!r} has no ANSI_SQL/SNOWFLAKE expression")


def _table_ref(dataset: dict[str, Any], qualified_schema: str) -> str:
    source = str(dataset.get("source", ""))
    parts = source.split(".")
    if len(parts) != 3:
        raise SystemExit(f"Dataset {dataset.get('name')!r} source {source!r} must be db.schema.table")
    table = parts[2].upper()
    return f"{qualified_schema}.{table}"


def _build_from_clause(model: dict[str, Any], qualified_schema: str) -> tuple[str, str]:
    datasets = {d["name"]: d for d in (model.get("datasets") or []) if d.get("name")}
    relationships = model.get("relationships") or []

    # Primary fact dataset: prefer the 'from' side of relationships, else first dataset.
    fact_name = relationships[0]["from"] if relationships else next(iter(datasets))
    joined = {fact_name}
    clauses = [f"{_table_ref(datasets[fact_name], qualified_schema)} AS {fact_name}"]

    for rel in relationships:
        src = rel["from"]
        dst = rel["to"]
        if src not in joined or dst in joined or dst not in datasets:
            continue
        on_parts = [
            f"{src}.{fc} = {dst}.{tc}"
            for fc, tc in zip(rel.get("from_columns") or [], rel.get("to_columns") or [])
        ]
        clauses.append(
            f"LEFT JOIN {_table_ref(datasets[dst], qualified_schema)} AS {dst} ON {' AND '.join(on_parts)}"
        )
        joined.add(dst)

    return fact_name, "\n".join(clauses)


def _tolerance(value: Decimal) -> Decimal:
    magnitude = abs(value)
    if magnitude <= Decimal("10"):
        return Decimal("0.0001")
    return max(Decimal("0.01"), magnitude * Decimal("0.000001"))


def _pick_join_check(model: dict[str, Any], fact_name: str) -> tuple[str, str] | None:
    """Pick (dimension_field_name, additive_metric_name) to verify relationship traversal."""
    dim_field: str | None = None
    for ds in model.get("datasets") or []:
        if ds.get("name") == fact_name:
            continue
        for field in ds.get("fields") or []:
            dim = field.get("dimension")
            if isinstance(dim, dict) and not dim.get("is_time", False):
                if field.get("name") == "category":
                    dim_field = "category"
                    break
                if dim_field is None and field.get("name"):
                    dim_field = str(field["name"])
        if dim_field == "category":
            break

    metrics = model.get("metrics") or []
    additive_metric: str | None = None
    for m in metrics:
        name = str(m.get("name", ""))
        expr = _metric_sql(m).strip().upper()
        if expr.startswith("SUM(") and "/" not in expr:
            if name == "net_revenue":
                additive_metric = name
                break
            if additive_metric is None:
                additive_metric = name

    if dim_field and additive_metric:
        return dim_field, additive_metric
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--view", default=None)
    args = parser.parse_args()

    views = load_view_manifest(args.config)
    if args.view:
        views = [v for v in views if v["name"].upper() == args.view.upper()]
        if not views:
            raise SystemExit(f"Semantic view {args.view!r} not found in {args.config}")

    cfg = connection_settings()
    failed = False

    with snowflake.connector.connect(**cfg) as conn, conn.cursor() as cur:
        for entry in views:
            view_name = entry["name"].upper()
            qualified_schema = target_schema_for(cfg, entry)
            osi_path = REPO_ROOT / entry["osi_document"]
            doc = yaml.safe_load(osi_path.read_text(encoding="utf8")) or {}
            model = doc["semantic_model"][0]
            metrics = model.get("metrics") or []
            if not metrics:
                raise SystemExit(f"{osi_path}: no metrics to reconcile")

            fact_name, from_clause = _build_from_clause(model, qualified_schema)
            metric_specs = [(m["name"], _metric_sql(m)) for m in metrics]

            fact_select = ", ".join(f"{expr} AS {name}" for name, expr in metric_specs)
            sv_select = ", ".join(f"AGG({name}) AS {name}" for name, _ in metric_specs)

            cur.execute(f"SELECT {fact_select} FROM {from_clause}")
            fact_row = cur.fetchone()
            cur.execute(f"SELECT {sv_select} FROM {qualified_schema}.{view_name}")
            sv_row = cur.fetchone()

            print(f"Reconciling {qualified_schema}.{view_name} dynamically against {entry['osi_document']}:")
            sv_values: dict[str, Decimal] = {}
            for idx, (name, _) in enumerate(metric_specs):
                fact_val = Decimal(str(fact_row[idx]))
                sv_val = Decimal(str(sv_row[idx]))
                sv_values[name] = sv_val
                diff = abs(fact_val - sv_val)
                ok = diff <= _tolerance(fact_val)
                mark = "OK" if ok else "MISMATCH"
                print(f"  [{mark}] {name}: fact={fact_val} | sv={sv_val} | diff={diff}")
                if not ok:
                    failed = True

            # Verify semantic relationship traversal across a joined dimension.
            join_check = _pick_join_check(model, fact_name)
            if join_check:
                dim_field, agg_metric = join_check
                cur.execute(
                    f"SELECT {dim_field}, AGG({agg_metric}) AS {agg_metric} "
                    f"FROM {qualified_schema}.{view_name} "
                    f"GROUP BY {dim_field} ORDER BY {agg_metric} DESC"
                )
                rows = cur.fetchall()
                if not rows:
                    print(f"  [MISMATCH] {dim_field} join returned 0 rows")
                    failed = True
                else:
                    grouped_sum = sum(Decimal(str(r[1])) for r in rows)
                    total_val = sv_values[agg_metric]
                    if abs(grouped_sum - total_val) > _tolerance(total_val):
                        print(
                            f"  [MISMATCH] {dim_field} sum ({grouped_sum}) != total {agg_metric} ({total_val})"
                        )
                        failed = True
                    else:
                        print(
                            f"  [OK] {dim_field} relationship join: {len(rows)} groups sum to {grouped_sum}"
                        )

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
