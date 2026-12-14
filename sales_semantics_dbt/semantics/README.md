# From dbt-owned semantics to an Ossie-owned Git contract

The initial runnable project has native dbt MetricFlow v2 semantics in `models/gold/_models.yml`.
With dbt Core 1.12, `dbt parse` / `dbt build` produces `target/osi_document.json`.
This is a generated artifact, not a second independently maintained source of truth.

## Demonstrate the round trip

1. Author and review the canonical Apache Ossie 0.1.1 contract in `../osi/sales.json` (projected automatically into `sales_semantics_dbt/osi/` by `scripts/run.py` for dbt 1.12 and validated locally with `python scripts/run.py mf validate`).
2. Push to `main` (or run `.github/workflows/snowflake-semantics-cd.yml`) to deploy `sales_semantics_snowflake` → `<database>.<schema>_GOLD.SV_SALES` and automatically reconcile all 9 metrics against `FCT_SALES`.
3. For manual drift inspection, `python sales_semantics_snowflake/scripts/export.py` writes Snowflake's Ossie YAML to `sales_semantics_snowflake/proposals/` without overwriting `../osi/sales.json`. Automated bidirectional proposal PRs are driven by `.github/workflows/osi-import-proposals.yml`.
4. Power BI split-TMDL export and PR sync run through `../sales_semantics_powerbi` and `.github/workflows/powerbi-semantics-ci.yml` using `apache/ossie-converters` (`ossie-microsoft`).

## Optional second phase: make Ossie itself the authoring source

- Create `osi/` in the project root and copy the reviewed, exported **dbt JSON** artifact to `osi/sales.json` in a Git branch. Start from `target/osi_document.json`, not the Snowflake YAML: the latter may omit dbt-specific metadata.
- Keep exactly one authoritative semantic definition: disable/remove the `semantic_model:` and `metrics:` definitions in `models/gold/_models.yml` in the same branch. Do not leave both enabled, since duplicate entities/metrics may cause parsing errors.
- Run `dbt parse --no-partial-parse --profiles-dir .` (or through the Python wrapper) and verify all nine metrics, dimensions and relationships are retained. dbt 1.12 accepts Ossie JSON 0.1.0/0.1.1, and each dataset source must match an actual dbt model. Rebind qualified names when moving between environments; this demo uses one development environment. Do not commit generated artifacts in `target/`.
- Reject unsupported conversion warnings, reconcile the same totals and grouped results in each consumer, and require a pull request before deployment. Once verified, commit `osi/sales.json` as the golden semantic contract.
- Publish the approved source with `python scripts/run.py publish --document osi/sales.json` and use the appropriate Power BI conversion workflow. Treat platform-originated changes as proposals, not automatic writes to the canonical file.

This optional migration is documented, not executed or validated here. SQL row-level business logic remains in dbt transformations; Ossie governs metric definitions, aggregation, joins and dimension meaning. Not every dialect or advanced expression round-trips losslessly.

References:
- https://docs.getdbt.com/docs/build/ossie-semantic-models
- https://www.snowflake.com/en/developers/guides/getting-started-with-dbt-and-semantic-views-using-apache-ossie/
- https://www.snowflake.com/en/developers/guides/connect-power-bi-with-ossie-semantics/
- https://github.com/apache/ossie-converters
