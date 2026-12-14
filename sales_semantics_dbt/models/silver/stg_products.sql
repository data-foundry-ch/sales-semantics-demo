select
    upper(trim(product_id)) as product_id,
    trim(product_name) as product_name,
    trim(category) as category,
    list_price_eur::number(18,4) as list_price_eur,
    standard_cost_eur::number(18,4) as standard_cost_eur
from {{ ref('raw_products') }}
