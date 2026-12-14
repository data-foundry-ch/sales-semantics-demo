# Sales Semantics Demo — Apache Ossie Canonical Semantic Layer

> **Experimental / Work in Progress:** This repository is an early, experimental proof of concept built to explore Apache Ossie interoperability across dbt, Snowflake, and Power BI. Expect rough edges and evolving conventions — fork it and plug in your own Snowflake and Power BI environments to try it out.

A monorepo demonstrating **Apache Ossie (OSI `0.1.1`)** as a single Git-managed semantic contract that feeds **dbt / MetricFlow**, **Snowflake Semantic Views**, and **Power BI Semantic Models (`.pbip`)** through automated, bidirectional CI/CD and converters.

```mermaid
flowchart TB
    OSI["<b>Apache Ossie</b><br/>Git Repository · Canonical semantic definitions<br/><code>osi/sales.json</code>"]
    CICD["<b>CI/CD + Converters</b><br/>Validation · Translation · Automated export/import<br/><code>.github/workflows/</code>"]
    DBT["<b>dbt</b><br/>MetricFlow<br/><code>sales_semantics_dbt/</code>"]
    SF["<b>Snowflake</b><br/>Semantic Views (<code>SV_SALES</code>)<br/><code>sales_semantics_snowflake/</code>"]
    PBI["<b>Power BI</b><br/>Semantic Models (<code>.pbip</code> / TMDL)<br/><code>sales_semantics_powerbi/</code>"]

    OSI <--> CICD
    CICD <--> DBT
    CICD <--> SF
    CICD <--> PBI
```

## Monorepo Layout

| Path | Role |
|---|---|
| `osi/sales.json` | **Canonical Apache Ossie `0.1.1` contract** — 4 datasets (`sales_lines`, `customers`, `products`, `sales_reps`), 3 relationships, and 10 business metrics (including multi-dialect overrides: `ANSI_SQL`, `SNOWFLAKE`, and `DAX`). |
| `osi/scripts/dialect_projection.py` | Multi-dialect projection layer filtering `osi/sales.json` per consumer (`dbt`, `snowflake`, `powerbi_export`) and extracting explicit `DAX` overrides for Power BI TMDL. |
| `osi/scripts/compare_proposal.py` | Drift detector comparing consumer exports (Snowflake, Power BI, dbt) against `osi/sales.json` and generating Markdown PR reports. |
| `sales_semantics_dbt/` | **dbt Core `1.12` + MetricFlow** bronze/silver/gold warehouse pipeline (`FCT_SALES`, `DIM_*`). Automatically projects `../osi/sales.json` into gitignored `sales_semantics_dbt/osi/` for native dbt 1.12 auto-discovery. |
| `sales_semantics_snowflake/` | **Snowflake Semantic Views** CD package deploying `SALES_ANALYTICS.SALES_DEMO_GOLD.SV_SALES` via `SYSTEM$CREATE_SEMANTIC_VIEW_FROM_OSSIE_YAML`, dynamically reconciling all Ossie metrics against gold tables, and exporting live YAML for drift checks. |
| `sales_semantics_powerbi/` | **Power BI Project (`.pbip`)** using PBIR v4.0 + split TMDL v4.0 with Snowflake Import bindings (`config/source_bindings.yml`) synced via official [`apache/ossie-converters`](https://github.com/apache/ossie-converters) (`ossie-microsoft`). |
| `.github/workflows/` | 4 GitHub Actions workflows automating validation, forward deployment/sync, and reverse drift-proposal PRs. |

## Bidirectional CI/CD Workflows

### Forward Sync (`osi/sales.json` → Consumers)

| Workflow | Trigger | What it does |
|---|---|---|
| [`.github/workflows/dbt-ci.yml`](.github/workflows/dbt-ci.yml) | PR / push to `main` (`osi/**`, `sales_semantics_dbt/**`) | Runs offline SQLite + Ossie contract validation on PRs; on `main`, projects `osi/sales.json`, runs `dbt parse`, `mf validate`, and `dbt build` in Snowflake. |
| [`.github/workflows/snowflake-semantics-cd.yml`](.github/workflows/snowflake-semantics-cd.yml) | PR / push to `main` (`osi/**`, `sales_semantics_snowflake/**`) + after `dbt CI/CD` on `main` | Validates `osi/sales.json` offline on PRs; on `main`, deploys `SV_SALES` via `deploy.py` and dynamically reconciles every metric + dimension join via `reconcile.py`. |
| [`.github/workflows/powerbi-semantics-ci.yml`](.github/workflows/powerbi-semantics-ci.yml) | PR / push to `main` (`osi/**`, `sales_semantics_powerbi/**`) | Validates bindings & PBIP/PBIR links (`--pre-export`), runs `ossie-microsoft export --pbip` with `.NET 10` TOM assemblies, verifies zero placeholder DAX measures, validates generated TMDL coverage, and opens/updates sync PR `chore/sync-powerbi-from-osi` on `main`. |

### Reverse Sync (`Consumers` → Governance Proposal PR into `osi/`)

[`.github/workflows/osi-import-proposals.yml`](.github/workflows/osi-import-proposals.yml) detects semantic changes made in any consumer and opens a review PR staging the imported proposal under `osi/proposals/` without ever overwriting canonical `osi/sales.json` directly:

| Consumer | Trigger | Proposal PR Branch |
|---|---|---|
| **Power BI** (`SalesSemantics.SemanticModel/**`) | Push to `main`, daily `07:00 UTC`, or manual dispatch | `proposal/import-powerbi-osi` |
| **dbt** (`sales_semantics_dbt/models/**`) | Push to `main`, daily `07:00 UTC`, or manual dispatch (runs `dbt parse` offline) | `proposal/import-dbt-osi` |
| **Snowflake** (`SV_SALES` live in Snowsight) | Daily `07:00 UTC` or manual dispatch | `proposal/import-snowflake-osi` |

## Semantic Contract Summary (`osi/sales.json`)

- **Grain:** Completed European B2B EUR sales order lines (`FCT_SALES`), with approved returns netted against original sales and attributed to `order_date`.
- **Datasets & Relationships:** `sales_lines` → `customers` (`customer_id`), `products` (`product_id`), `sales_reps` (`sales_rep_id`).
- **10 Metrics:** `gross_sales`, `total_discounts`, `total_refunds`, `net_revenue`, `gross_profit`, `units_sold`, `completed_orders`, `gross_margin` (`ANSI_SQL` + `DAX`), `average_order_value` (`ANSI_SQL` + `DAX`), and `direct_net_revenue` (multi-dialect filtered metric: `ANSI_SQL` `CASE WHEN`, `SNOWFLAKE` `IFF`, and `DAX` `CALCULATE`).

## Local Quickstart

### 1. Configure local Snowflake credentials (gitignored)

Copy `sales_semantics_dbt/connections.yaml.example` to `sales_semantics_dbt/connections.yaml` and place your Snowflake Programmatic Access Token (PAT) in `sales_semantics_dbt/.env`:

```dotenv
SNOWFLAKE_TOKEN=your_programmatic_access_token
```

Both `sales_semantics_dbt` and `sales_semantics_snowflake` automatically read these local gitignored files during development and switch to GitHub Secrets/Variables in CI.

### 2. dbt + MetricFlow (`sales_semantics_dbt/`)

```powershell
cd sales_semantics_dbt
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python scripts/validate_local.py
python scripts/run.py dbt debug
python scripts/run.py dbt build
python scripts/run.py mf validate
python scripts/run.py mf query --metrics net_revenue,gross_margin,average_order_value --group-by customer_id__region --order -net_revenue
```

### 3. Snowflake Semantic Views (`sales_semantics_snowflake/`)

```powershell
python sales_semantics_snowflake/scripts/validate.py
python sales_semantics_snowflake/scripts/deploy.py
python sales_semantics_snowflake/scripts/reconcile.py
python sales_semantics_snowflake/scripts/export.py --view SV_SALES --overwrite
python osi/scripts/compare_proposal.py --canonical osi/sales.json --proposal sales_semantics_snowflake/proposals/sv_sales_snowflake.yaml --source-type snowflake --fail-on-drift
```

### 4. Power BI PBIP (`sales_semantics_powerbi/`)

```powershell
python sales_semantics_powerbi/scripts/sync_from_osi.py validate
```

Open `sales_semantics_powerbi/SalesSemantics.pbip` in Power BI Desktop to refresh Snowflake Import tables and inspect the 9 DAX measures. To run `ossie-microsoft export --pbip` locally, install [`apache/ossie-converters`](https://github.com/apache/ossie-converters) and `.NET 10 SDK` (this runs automatically on every PR/push in GitHub Actions).

## GitHub Repository Setup

To run all 4 GitHub Actions workflows end-to-end:

1. **Workflow PR permissions:** In **Settings → Actions → General → Workflow permissions**, enable **"Allow GitHub Actions to create and approve pull requests"** (required for `chore/sync-powerbi-from-osi` and `proposal/import-*-osi` PRs).
2. **GitHub Environments:** Create environments `snowflake-dbt` and `snowflake-semantics` under **Settings → Environments** with:
   - **Secrets:** `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_TOKEN` (or `SNOWFLAKE_PRIVATE_KEY` + optional `SNOWFLAKE_PRIVATE_KEY_PASSPHRASE` for RSA key-pair auth)
   - **Variables (or Secrets):** `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE` (default `SALES_ANALYTICS`), `SNOWFLAKE_SCHEMA` (default `SALES_DEMO`), `SNOWFLAKE_AUTHENTICATOR` (default `programmatic_access_token`)
