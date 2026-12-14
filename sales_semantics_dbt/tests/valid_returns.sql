select r.* from {{ ref('stg_returns') }} r
join {{ ref('stg_order_lines') }} l on r.order_line_id = l.order_line_id
join {{ ref('stg_orders') }} o on l.order_id = o.order_id
where r.return_quantity <= 0 or r.return_status not in ('APPROVED','REJECTED')
   or r.return_date < o.order_date or (r.return_status = 'APPROVED' and o.order_status <> 'COMPLETED')
