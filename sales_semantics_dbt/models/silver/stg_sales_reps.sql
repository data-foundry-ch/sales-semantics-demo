select
    upper(trim(sales_rep_id)) as sales_rep_id,
    trim(sales_rep_name) as sales_rep_name,
    trim(region) as region,
    trim(team) as team
from {{ ref('raw_sales_reps') }}
