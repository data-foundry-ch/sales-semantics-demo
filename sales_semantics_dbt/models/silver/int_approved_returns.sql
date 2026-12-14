-- One row per line; aggregate before joining to avoid fanout.
select order_line_id, sum(return_quantity) as approved_return_quantity
from {{ ref('stg_returns') }}
where return_status = 'APPROVED'
group by order_line_id
