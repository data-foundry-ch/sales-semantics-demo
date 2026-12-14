select
    upper(trim(order_line_id)) as order_line_id,
    upper(trim(order_id)) as order_id,
    line_number::number(12,0) as line_number,
    upper(trim(product_id)) as product_id,
    quantity::number(12,0) as quantity,
    unit_price_eur::number(18,4) as unit_price_eur,
    discount_pct::number(18,4) as discount_pct,
    unit_cost_eur::number(18,4) as unit_cost_eur
from {{ ref('raw_order_lines') }}
