# Sales Semantics | dbt Core + Snowflake

A self-contained, synthetic European B2B sales department demo, designed to illustrate bronze/silver/gold architecture and prepare a semantic interoperability experiment with Apache Ossie. No external source systems, SaaS accounts, dbt Cloud or paid semantic-layer service are required to build the warehouse models. Snowflake compute and storage are still required.

## Architecture

```mermaid
flowchart LR
    CSV[Six CSV extracts] --> B[Bronze: raw seed tables]
    B --> S[Silver: typed staging views]
    S --> I[Silver: returns + sales lines]
    I --> F[Gold: FCT_SALES]
    S --> D[Gold: dimensions]
    F --> M[dbt semantic definitions]
    D --> M
    M --> O[Generated Ossie JSON]
    O --> V[Snowflake SV_SALES]
    O -. converter workflow .-> P[Power BI]
```

Default database: `SALES_ANALYTICS`. The standard dbt schema naming macro is intentionally retained for isolation: with `schema: SALES_DEMO`, dbt appends `_BRONZE`, `_SILVER` and `_GOLD`. Change the database or schema prefix through the profile / environment variables. No custom schema-name override is needed.

| Snowflake schema | Objects | Materialization |
|---|---|---|
| SALES_DEMO_BRONZE | RAW_CUSTOMERS, RAW_PRODUCTS, RAW_SALES_REPS, RAW_ORDERS, RAW_ORDER_LINES, RAW_RETURNS | CSV seed tables |
| SALES_DEMO_SILVER | STG_CUSTOMERS, STG_PRODUCTS, STG_SALES_REPS, STG_ORDERS, STG_ORDER_LINES, STG_RETURNS, INT_APPROVED_RETURNS, INT_SALES_LINES | Views |
| SALES_DEMO_GOLD | DIM_CUSTOMERS, DIM_PRODUCTS, DIM_SALES_REPS, DIM_DATE, FCT_SALES | Tables |
| SALES_DEMO_GOLD | SV_SALES | Optional native semantic view |

Bronze uses `ref()` to refer to dbt-managed seeds rather than pretending the tables were loaded by an external ELT system. For production, replace seed references with declared `source()` references to ingestion-managed tables.

## Setup (Python 3.12 recommended)

From the project directory:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cp connections.yaml.example connections.yaml  # PowerShell: Copy-Item connections.yaml.example connections.yaml
```

Edit `connections.yaml` with your own Snowflake account identifier, user, role, warehouse, database and schema. `profiles.yml` is a safe, environment-variable-based template and is already wired to the `sales_semantics` profile. The Python wrapper converts the YAML settings to environment variables for dbt. Explicit environment variables take precedence. `connections.yaml` is gitignored; it is a project-specific convenience, not a native Snowflake or dbt config format. An optional `connections.toml.example` is also provided for native Snowflake Python Connector use outside the wrapper.

Default authentication is browser SSO. If you use key-pair or OAuth, configure the adapter's supported authentication fields in your local profile and use a matching Python connector configuration for the optional publication script. The wrapper is designed for browser SSO, not unattended CI. Never commit passwords or keys.

Run `../sales_semantics_snowflake/sql/00_setup.sql` in Snowsight if you need a sandbox, or use an existing database with the appropriate permissions. The dbt role needs USAGE on the warehouse and database, and rights to create target schemas or create tables/views in the existing schemas. Do not point the demo at production. Snowflake Semantic View deployment is handled separately in `../sales_semantics_snowflake` via GitHub Actions (`.github/workflows/snowflake-semantics-cd.yml`).

```bash
python scripts/run.py dbt debug
python scripts/run.py dbt parse --no-partial-parse
python scripts/run.py dbt build
python scripts/run.py dbt docs generate
python scripts/run.py dbt docs serve
```

`dbt build` includes seeds, SQL models and data tests. To rerun seed creation after altering seed column types: `python scripts/run.py dbt seed --full-refresh` then `python scripts/run.py dbt build --exclude resource_type:seed` (or rerun a normal build).

Alternatively use standard dbt commands directly after setting the SNOWFLAKE_* environment variables referenced in `profiles.yml`, for example `dbt build --profiles-dir .`. There are no dbt package dependencies.

## Data and business rules

Sales period: 2025; returns can occur in early 2026. All amounts are EUR excluding VAT and shipping. Customer names, reps, products and transactions are fictional. Returns are credited against the original order date, not the return processing date (a deliberate business choice). Only completed orders contribute to the gold sales fact. Fully returned orders still count as completed orders. This is operational sales analytics, not an accounting revenue recognition model. The fact grain is one completed order line, not an order. `INT_APPROVED_RETURNS` aggregates returns before the fact join to avoid duplication.

| Seed | Rows |
|---|---:|
| raw_customers | 100 |
| raw_products | 24 |
| raw_sales_reps | 12 |
| raw_orders | 600 |
| raw_order_lines | 1,496 |
| raw_returns | 228 |

The 9 semantic metrics are authored in the monorepo-root `../osi/sales.json` (Apache Ossie 0.1.1, projected into `sales_semantics_dbt/osi/` automatically by `scripts/run.py` for dbt 1.12) and cover gross sales, discounts, refunds, net revenue, gross profit, units sold, completed orders, gross margin, and average order value. Distinct order counts and ratios are calculated at the requested grouping grain, not summed from pre-aggregated groups. Dimensions include customer region/segment, product category, salesperson/team, order date and sales channel.

- Net revenue = gross completed sales − discounts − approved refunds.
- Gross profit = net revenue − cost of retained units (assumes returned units reverse COGS).
- Gross margin = gross profit / net revenue (decimal, format as percent).
- Average order value = net revenue / distinct completed orders.

## Validation and semantics

```bash
python scripts/validate_local.py
python scripts/run.py mf validate
python scripts/run.py mf list-metrics
python scripts/run.py mf explain --metrics net_revenue,gross_margin --group-by customer_id__region,metric_time__quarter
python scripts/run.py mf query --metrics net_revenue,gross_margin,average_order_value --group-by customer_id__region --order -net_revenue
```

The local validation script requires only Python's standard library; it exercises the SQL transformation logic against in-memory SQLite with explicitly adapted Snowflake casts/date handling, validates the five singular data tests, and reconciles totals. It does **not** replace a real Snowflake/dbt build. `validation/expected_totals.json` is the independent CSV-based baseline. Snowflake Semantic View deployment and reconciliation (`SV_SALES` vs. `FCT_SALES`) live in the sibling `../sales_semantics_snowflake/` package and run via `.github/workflows/snowflake-semantics-cd.yml`.

Start from `../osi/sales.json` as the canonical Apache Ossie 0.1.1 semantic contract parsed natively by dbt 1.12, queried locally via MetricFlow, deployed to Snowflake `SV_SALES`, and converted to Power BI via `ossie-microsoft`. See [semantics/README.md](semantics/README.md) for the Git-based round-trip approach and Power BI handoff. Ossie is an interchange format, not a query engine.
