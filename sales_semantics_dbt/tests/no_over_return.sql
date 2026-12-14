select * from {{ ref('int_sales_lines') }} where returned_quantity > quantity or returned_quantity < 0
