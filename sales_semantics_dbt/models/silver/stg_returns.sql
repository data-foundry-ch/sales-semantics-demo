select
    upper(trim(return_id)) as return_id,
    upper(trim(order_line_id)) as order_line_id,
    to_date(return_date, 'YYYY-MM-DD') as return_date,
    return_quantity::number(12,0) as return_quantity,
    upper(trim(return_status)) as return_status
from {{ ref('raw_returns') }}
