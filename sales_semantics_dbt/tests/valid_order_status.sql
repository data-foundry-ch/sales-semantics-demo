select * from {{ ref('stg_orders') }} where order_status not in ('COMPLETED','OPEN','CANCELLED') or currency <> 'EUR'
