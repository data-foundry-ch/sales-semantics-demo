select
    upper(trim(customer_id)) as customer_id,
    trim(customer_name) as customer_name,
    upper(trim(country)) as country,
    trim(region) as region,
    upper(trim(segment)) as segment
from {{ ref('raw_customers') }}
