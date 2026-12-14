select
    upper(trim(order_id)) as order_id,
    upper(trim(customer_id)) as customer_id,
    upper(trim(sales_rep_id)) as sales_rep_id,
    to_date(order_date, 'YYYY-MM-DD') as order_date,
    upper(trim(order_status)) as order_status,
    upper(trim(channel)) as channel,
    upper(trim(currency)) as currency
from {{ ref('raw_orders') }}
