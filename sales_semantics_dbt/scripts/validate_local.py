"""Offline smoke test of seed keys, actual model SQL and singular tests (SQLite approximation)."""
import csv
import json
from pathlib import Path
import re
import sqlite3

root = Path(__file__).resolve().parents[1]
expected = json.loads((root/'validation/expected_totals.json').read_text())
conn = sqlite3.connect(':memory:')
conn.create_function('TO_DATE', 2, lambda value, fmt: value)
for path in sorted((root/'seeds').glob('*.csv')):
    with path.open(newline='') as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames
        rows = list(reader)
    assert len(rows) == expected['seed_counts'][path.stem]
    id_col = cols[0]
    assert len({row[id_col] for row in rows}) == len(rows)
    types = ['REAL' if (c.endswith('_eur') or c == 'discount_pct') else 'INTEGER' if c in ('quantity','line_number','return_quantity') else 'TEXT' for c in cols]
    conn.execute(f'CREATE TABLE {path.stem} ({", ".join(c+" "+t for c,t in zip(cols,types))})')
    conn.executemany(f'INSERT INTO {path.stem} VALUES ({", ".join("?" for _ in cols)})', [tuple(row[c] for c in cols) for row in rows])


def adapt(path):
    sql = path.read_text()
    sql = re.sub(r"\{\{\s*ref\('([^']+)'\)\s*\}\}", r'\1', sql)
    return re.sub(r'::number\(\d+,\d+\)', '', sql, flags=re.I)


silver = root/'models/silver'
gold = root/'models/gold'
paths = sorted(silver.glob('stg_*.sql')) + [silver/'int_approved_returns.sql', silver/'int_sales_lines.sql'] + sorted(gold.glob('dim_*.sql')) + [gold/'fct_sales.sql']
for path in paths:
    if path.stem == 'dim_date':
        # Snowflake GENERATOR is not available locally; calendar is validated separately in dbt.
        continue
    conn.execute(f'CREATE TABLE {path.stem} AS {adapt(path)}')
for path in sorted((root/'tests').glob('*.sql')):
    # SQLite uses binary floating point; soften equality only for the reconciliation test.
    sql = adapt(path).replace('e.net_revenue <> a.net_revenue', 'abs(e.net_revenue - a.net_revenue) > 0.005')
    assert not conn.execute(sql).fetchall(), f'Failed: {path.name}'
values = conn.execute('''SELECT COUNT(*), COUNT(DISTINCT order_id), SUM(gross_amount_eur),
SUM(discount_amount_eur), SUM(refund_amount_eur), SUM(net_revenue_eur), SUM(gross_profit_eur),
SUM(net_units), SUM(gross_profit_eur)/SUM(net_revenue_eur), SUM(net_revenue_eur)/COUNT(DISTINCT order_id)
FROM fct_sales''').fetchone()
keys = ['completed_line_count','completed_orders','gross_sales','total_discounts','total_refunds','net_revenue','gross_profit','units_sold','gross_margin','average_order_value']
for key, value in zip(keys, values):
    assert abs(float(expected[key])-value)<0.005, f'{key}: {value} != {expected[key]}'
# Assert actual referential integrity for the fact keys.
for dim, key in [('dim_customers','customer_id'),('dim_products','product_id'),('dim_sales_reps','sales_rep_id')]:
    assert not conn.execute(f'SELECT f.{key} FROM fct_sales f LEFT JOIN {dim} d ON f.{key}=d.{key} WHERE d.{key} IS NULL').fetchall()

# Assert canonical repo-root Apache Ossie 0.1.1 contract is structurally valid and mapped to gold models.
osi_path = root.parent / 'osi' / 'sales.json'
assert osi_path.exists(), f'Missing canonical Ossie contract at {osi_path}'
osi_doc = json.loads(osi_path.read_text(encoding='utf8'))
assert osi_doc.get('version') == '0.1.1', f'Unexpected Ossie version: {osi_doc.get("version")}'
osi_model = osi_doc['semantic_model'][0]
gold_stems = {p.stem.lower() for p in gold.glob('*.sql')}
for ds in osi_model.get('datasets', []):
    table = ds['source'].split('.')[-1].lower()
    assert table in gold_stems, f'Ossie dataset {ds["name"]} references unknown gold model {table}'
osi_metrics = osi_model.get('metrics', [])
assert osi_metrics, f'No metrics declared in {osi_path}'
for m in osi_metrics:
    dialects = (m.get('expression') or {}).get('dialects') or []
    assert any(d.get('dialect') in ('ANSI_SQL', 'SNOWFLAKE') and d.get('expression') for d in dialects), (
        f'Metric {m.get("name")} missing ANSI_SQL/SNOWFLAKE expression'
    )

print(f'PASS: {len(expected["seed_counts"])} seeds, 5 singular tests, 10 reconciliation totals, 3 fact FK checks, {len(osi_metrics)} Ossie metrics.')
