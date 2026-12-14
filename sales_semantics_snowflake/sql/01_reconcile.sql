-- Defaults; replace database/schema prefix if your target environment differs.
SELECT COUNT(*) AS completed_line_count,
       COUNT(DISTINCT order_id) AS completed_orders,
       SUM(gross_amount_eur) AS gross_sales,
       SUM(discount_amount_eur) AS total_discounts,
       SUM(refund_amount_eur) AS total_refunds,
       SUM(net_revenue_eur) AS net_revenue,
       SUM(gross_profit_eur) AS gross_profit,
       SUM(net_units) AS units_sold,
       SUM(gross_profit_eur) / NULLIF(SUM(net_revenue_eur), 0) AS gross_margin,
       SUM(net_revenue_eur) / NULLIF(COUNT(DISTINCT order_id), 0) AS average_order_value
FROM SALES_ANALYTICS.SALES_DEMO_GOLD.FCT_SALES;

-- After deploying SV_SALES, compare against the direct fact query above.
SELECT AGG(gross_sales) AS gross_sales,
       AGG(total_discounts) AS total_discounts,
       AGG(total_refunds) AS total_refunds,
       AGG(net_revenue) AS net_revenue,
       AGG(gross_profit) AS gross_profit,
       AGG(units_sold) AS units_sold,
       AGG(completed_orders) AS completed_orders,
       AGG(gross_margin) AS gross_margin,
       AGG(average_order_value) AS average_order_value
FROM SALES_ANALYTICS.SALES_DEMO_GOLD.SV_SALES;

-- Exercise a relationship from the semantic view.
SELECT category,
       AGG(net_revenue) AS net_revenue,
       AGG(gross_margin) AS gross_margin
FROM SALES_ANALYTICS.SALES_DEMO_GOLD.SV_SALES
GROUP BY category
ORDER BY net_revenue DESC;
