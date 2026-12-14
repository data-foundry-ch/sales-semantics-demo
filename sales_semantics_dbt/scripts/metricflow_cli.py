"""Local MetricFlow runner backed by target/semantic_manifest.json and Snowflake."""
from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path
import re
from typing import Any, Optional, Sequence

from metricflow.data_table.mf_table import MetricFlowDataTable
from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
from metricflow.protocols.sql_client import SqlClient, SqlEngine
from metricflow.sql.render.snowflake import SnowflakeSqlPlanRenderer
from metricflow.sql.render.sql_plan_renderer import SqlPlanRenderer
from metricflow_semantic_interfaces.implementations.semantic_manifest import PydanticSemanticManifest
from metricflow_semantic_interfaces.implementations.semantic_model import (
    PydanticSemanticModelDefaults,
)
from metricflow_semantic_interfaces.type_enums import DimensionType
from metricflow_semantic_interfaces.validations.semantic_manifest_validator import (
    SemanticManifestValidator,
)
from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup
from metricflow_semantics.sql.sql_bind_parameters import SqlBindParameterSet


def _normalize_cell(value: Any) -> Any:
    if isinstance(value, datetime.datetime) and value.tzinfo is not None:
        return value.replace(tzinfo=None)
    return value


class SnowflakeSqlClient(SqlClient):
    """Minimal MetricFlow SqlClient backed by snowflake-connector-python."""

    def __init__(self, conn_params: Optional[dict[str, str]] = None) -> None:
        self._conn_params = conn_params
        self._renderer = SnowflakeSqlPlanRenderer()
        self._conn = None

    @property
    def sql_engine_type(self) -> SqlEngine:
        return SqlEngine.SNOWFLAKE

    @property
    def sql_plan_renderer(self) -> SqlPlanRenderer:
        return self._renderer

    def _connect(self):
        if self._conn is None:
            if not self._conn_params:
                raise RuntimeError("Snowflake connection parameters are required to execute queries.")
            import snowflake.connector

            self._conn = snowflake.connector.connect(**self._conn_params)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _bind(self, sql_bind_parameter_set: SqlBindParameterSet) -> Optional[dict[str, Any]]:
        if not sql_bind_parameter_set or not sql_bind_parameter_set.param_dict:
            return None
        return {k: v.value for k, v in sql_bind_parameter_set.param_dict.items()}

    def query(
        self,
        stmt: str,
        sql_bind_parameter_set: SqlBindParameterSet = SqlBindParameterSet(),
    ) -> MetricFlowDataTable:
        conn = self._connect()
        params = self._bind(sql_bind_parameter_set)
        with conn.cursor() as cur:
            cur.execute(stmt, params) if params else cur.execute(stmt)
            col_names = [desc[0].lower() for desc in (cur.description or [])]
            rows = [tuple(_normalize_cell(cell) for cell in row) for row in cur.fetchall()]
        return MetricFlowDataTable.create_from_rows(column_names=col_names, rows=rows)

    def execute(
        self,
        stmt: str,
        sql_bind_parameter_set: SqlBindParameterSet = SqlBindParameterSet(),
    ) -> None:
        conn = self._connect()
        params = self._bind(sql_bind_parameter_set)
        with conn.cursor() as cur:
            cur.execute(stmt, params) if params else cur.execute(stmt)

    def dry_run(
        self,
        stmt: str,
        sql_bind_parameter_set: SqlBindParameterSet = SqlBindParameterSet(),
    ) -> None:
        self.execute(f"EXPLAIN {stmt}", sql_bind_parameter_set)

    def render_bind_parameter_key(self, bind_parameter_key: str) -> str:
        return f"%({bind_parameter_key})s"


def _split_csv(values: Optional[Sequence[str]]) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for item in values:
        out.extend(part.strip() for part in item.split(",") if part.strip())
    return out


def _infer_osi_agg_time_dimensions(manifest: PydanticSemanticManifest) -> PydanticSemanticManifest:
    """Fill default agg_time_dimension for Ossie-converted semantic models with a single TIME dimension.

    Apache Ossie 0.1.1 does not carry MetricFlow's `agg_time_dimension` metadata, so
    dbt's OSIToMSIConverter leaves `defaults` unset. When a semantic model has exactly
    one TIME dimension, inferring it as the default allows MetricFlow to build the
    semantic graph and execute queries without modifying the Ossie source contract.
    """
    for sm in manifest.semantic_models:
        if sm.defaults is not None and sm.defaults.agg_time_dimension:
            continue
        time_dims = [d.name for d in sm.dimensions if d.type == DimensionType.TIME]
        if len(time_dims) == 1:
            sm.defaults = PydanticSemanticModelDefaults(agg_time_dimension=time_dims[0])
    return manifest


def _normalize_osi_metric_exprs(raw: dict[str, Any]) -> dict[str, Any]:
    """Fix dbt 1.12 OSIToMSIConverter fallback on filtered aggregations like SUM(CASE WHEN sm.col ...).

    When OSIToMSIConverter falls back to raw `expr` while still setting `metric_aggregation_params.agg`,
    the outer aggregation function and `<semantic_model>.` column qualifiers remain in `expr`, causing
    MetricFlow to render `SUM(SUM(CASE WHEN sales_lines.channel ...))`. Unwrap the redundant outer agg
    and strip the `<semantic_model>.` prefix so MetricFlow renders valid Snowflake SQL.
    """
    agg_names = {"sum", "avg", "min", "max", "count"}
    for metric in raw.get("metrics") or []:
        tp = metric.get("type_params") or {}
        expr = tp.get("expr")
        agg_params = tp.get("metric_aggregation_params") or {}
        agg = str(agg_params.get("agg") or "").lower()
        sm_name = str(agg_params.get("semantic_model") or "")
        if not expr or agg not in agg_names:
            continue
        m = re.fullmatch(rf"\s*{agg}\s*\((.*)\)\s*", str(expr), flags=re.I | re.S)
        if not m:
            continue
        inner = m.group(1).strip()
        if sm_name:
            inner = re.sub(rf"\b{re.escape(sm_name)}\.", "", inner, flags=re.I)
        tp["expr"] = inner
    return raw


def _load_manifest(manifest_path: Path) -> PydanticSemanticManifest:
    if not manifest_path.exists():
        raise SystemExit(
            f"{manifest_path} not found. Run `python scripts/run.py dbt parse --no-partial-parse` first."
        )
    raw = json.loads(manifest_path.read_text(encoding="utf8"))
    raw = _normalize_osi_metric_exprs(raw)
    manifest = PydanticSemanticManifest.parse_obj(raw)
    return _infer_osi_agg_time_dimensions(manifest)


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime.datetime]:
    if not value:
        return None
    return datetime.datetime.fromisoformat(value)


def _preprocess_negative_order_args(args: Sequence[str]) -> list[str]:
    """Allow `--order -metric` without argparse mistaking `-metric` for a flag."""
    out: list[str] = []
    i = 0
    while i < len(args):
        token = args[i]
        if token == "--order" and i + 1 < len(args) and args[i + 1].startswith("-"):
            out.append(f"--order={args[i + 1]}")
            i += 2
        else:
            out.append(token)
            i += 1
    return out


def run_mf(args: Sequence[str], root: Path, conn_params: Optional[dict[str, str]]) -> int:
    parser = argparse.ArgumentParser(
        prog="python scripts/run.py mf",
        description="Validate, list, explain, and execute MetricFlow v2 semantic queries.",
    )
    parser.add_argument(
        "--manifest",
        default="target/semantic_manifest.json",
        help="Path to dbt semantic_manifest.json relative to project root.",
    )
    sub = parser.add_subparsers(dest="mf_command", required=True)

    sub.add_parser("validate", help="Validate semantic_manifest.json with MetricFlow rules")
    sub.add_parser("list-metrics", help="List available metrics and their types")

    dims = sub.add_parser("list-dimensions", help="List available dimensions (optionally for specific metrics)")
    dims.add_argument("--metrics", nargs="+", help="Comma- or space-separated metric names")

    for name, help_text in (
        ("explain", "Render Snowflake SQL for a MetricFlow query without executing it"),
        ("query", "Execute a MetricFlow query against Snowflake and display the result table"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--metrics", nargs="+", required=True, help="Comma- or space-separated metric names")
        cmd.add_argument("--group-by", nargs="+", default=None, help="Comma- or space-separated dimensions/entities")
        cmd.add_argument("--where", action="append", default=None, help="MetricFlow SQL filter expression")
        cmd.add_argument("--order", nargs="+", default=None, help="Comma- or space-separated order-by fields (prefix '-' for desc)")
        cmd.add_argument("--start-time", default=None, help="ISO start date/time (e.g. 2025-01-01)")
        cmd.add_argument("--end-time", default=None, help="ISO end date/time (e.g. 2025-12-31)")
        cmd.add_argument("--limit", type=int, default=None, help="Maximum number of rows to return")
        if name == "query":
            cmd.add_argument("--show-sql", action="store_true", help="Also print the generated Snowflake SQL")

    parsed = parser.parse_args(_preprocess_negative_order_args(args))
    manifest = _load_manifest(root / parsed.manifest)

    if parsed.mf_command == "validate":
        validator = SemanticManifestValidator[PydanticSemanticManifest]()
        issues = validator.validate_semantic_manifest(manifest)
        for warning in issues.warnings:
            print(f"[WARNING] {warning.message}")
        for error in issues.errors:
            print(f"[ERROR] {error.message}")
        if issues.has_blocking_issues:
            return 1
        print(
            f"Semantic manifest valid: {len(manifest.semantic_models)} semantic models, "
            f"{len(manifest.metrics)} metrics."
        )
        return 0

    client = SnowflakeSqlClient(conn_params if parsed.mf_command == "query" else None)
    try:
        engine = MetricFlowEngine(
            semantic_manifest_lookup=SemanticManifestLookup(manifest),
            sql_client=client,
        )

        if parsed.mf_command == "list-metrics":
            for metric in engine.list_metrics(include_dimensions=True):
                dim_names = ", ".join(d.dunder_name for d in metric.dimensions[:6])
                suffix = "..." if len(metric.dimensions) > 6 else ""
                print(f"- {metric.name} ({metric.type.value}): {metric.description or ''}")
                if dim_names:
                    print(f"    dimensions: {dim_names}{suffix}")
            return 0

        if parsed.mf_command == "list-dimensions":
            metric_names = _split_csv(parsed.metrics) or None
            for dim in engine.list_dimensions(metric_names=metric_names):
                print(f"- {dim.dunder_name} ({dim.type.value}): {dim.description or ''}")
            return 0

        request = MetricFlowQueryRequest.create(
            metric_names=_split_csv(parsed.metrics),
            group_by_names=_split_csv(parsed.group_by) or None,
            where_constraints=parsed.where,
            order_by_names=_split_csv(parsed.order) or None,
            time_constraint_start=_parse_iso_dt(parsed.start_time),
            time_constraint_end=_parse_iso_dt(parsed.end_time),
            limit=parsed.limit,
        )

        if parsed.mf_command == "explain":
            result = engine.explain(request)
            print(result.sql_statement.sql)
            return 0

        result = engine.query(request)
        if parsed.show_sql:
            print("-- Generated Snowflake SQL --")
            print(result.sql)
            print()
        if result.result_df is not None:
            print(result.result_df.text_format(float_decimals=4))
        return 0
    finally:
        client.close()
