with expected as (
    select count(*) as line_count, coalesce(sum(gross_amount_eur-discount_amount_eur-refund_amount_eur),0) as net_revenue
    from {{ ref('int_sales_lines') }} where order_status = 'COMPLETED'
), actual as (
    select count(*) as line_count, coalesce(sum(net_revenue_eur),0) as net_revenue from {{ ref('fct_sales') }}
)
select e.*, a.line_count as actual_count, a.net_revenue as actual_revenue
from expected e cross join actual a
where e.line_count <> a.line_count or e.net_revenue <> a.net_revenue
