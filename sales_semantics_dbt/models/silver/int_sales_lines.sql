-- Keep all statuses for auditing. Money is EUR, excluding VAT and shipping.
select
    l.order_line_id, l.order_id, l.line_number, l.product_id,
    o.customer_id, o.sales_rep_id, o.order_date, o.order_status, o.channel,
    l.quantity, l.unit_price_eur, l.discount_pct, l.unit_cost_eur,
    coalesce(r.approved_return_quantity, 0) as returned_quantity,
    round(l.quantity * l.unit_price_eur, 2) as gross_amount_eur,
    round(l.quantity * l.unit_price_eur * l.discount_pct, 2) as discount_amount_eur,
    round(coalesce(r.approved_return_quantity, 0) * l.unit_price_eur * (1-l.discount_pct), 2) as refund_amount_eur
from {{ ref('stg_order_lines') }} l
join {{ ref('stg_orders') }} o on l.order_id = o.order_id
left join {{ ref('int_approved_returns') }} r on l.order_line_id = r.order_line_id
