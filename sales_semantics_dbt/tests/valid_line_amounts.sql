select * from {{ ref('stg_order_lines') }} where quantity <= 0 or discount_pct not between 0 and 1 or unit_price_eur < 0 or unit_cost_eur < 0
