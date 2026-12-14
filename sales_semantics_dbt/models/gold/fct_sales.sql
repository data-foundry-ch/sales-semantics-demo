-- Grain: one completed order line. Refunds are attributed to original order date.
select
    order_line_id, order_id, line_number, product_id, customer_id, sales_rep_id,
    order_date, channel, quantity, returned_quantity,
    quantity - returned_quantity as net_units,
    gross_amount_eur, discount_amount_eur, refund_amount_eur,
    gross_amount_eur - discount_amount_eur - refund_amount_eur as net_revenue_eur,
    round((quantity - returned_quantity) * unit_cost_eur, 2) as cogs_eur,
    gross_amount_eur - discount_amount_eur - refund_amount_eur
        - round((quantity - returned_quantity) * unit_cost_eur, 2) as gross_profit_eur
from {{ ref('int_sales_lines') }}
where order_status = 'COMPLETED'
