-- Retail Sales & Customer Behavior SQL Analytics Queries
-- Demonstrates CTEs, Window Functions (RANK, LAG, SUM OVER), and RFM Scoring

-- 1. Monthly Revenue, Profit Margin, and MoM Growth %
WITH monthly_metrics AS (
    SELECT
        d.month_label,
        COUNT(DISTINCT f.order_id) AS total_orders,
        SUM(f.quantity) AS units_sold,
        ROUND(SUM(f.net_revenue), 2) AS net_revenue,
        ROUND(SUM(f.gross_profit), 2) AS gross_profit
    FROM fact_sales f
    JOIN dim_date d ON f.date_key = d.date_key
    GROUP BY d.month_label
)
SELECT
    month_label,
    total_orders,
    units_sold,
    net_revenue,
    gross_profit,
    ROUND(gross_profit * 100.0 / NULLIF(net_revenue, 0), 2) AS profit_margin_pct,
    ROUND(
        (net_revenue - LAG(net_revenue) OVER (ORDER BY month_label)) * 100.0
        / NULLIF(LAG(net_revenue) OVER (ORDER BY month_label), 0),
        2
    ) AS mom_growth_pct
FROM monthly_metrics
ORDER BY month_label;

-- 2. Category Performance & Cumulative Revenue Share (Pareto Analysis)
WITH category_rev AS (
    SELECT
        p.category,
        COUNT(DISTINCT f.order_id) AS orders,
        SUM(f.quantity) AS units_sold,
        ROUND(SUM(f.net_revenue), 2) AS revenue,
        ROUND(SUM(f.gross_profit), 2) AS profit
    FROM fact_sales f
    JOIN dim_products p ON f.product_id = p.product_id
    GROUP BY p.category
)
SELECT
    category,
    orders,
    units_sold,
    revenue,
    profit,
    ROUND(revenue * 100.0 / SUM(revenue) OVER (), 2) AS revenue_share_pct,
    ROUND(
        SUM(revenue) OVER (ORDER BY revenue DESC ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        * 100.0 / SUM(revenue) OVER (),
        2
    ) AS cumulative_share_pct,
    RANK() OVER (ORDER BY revenue DESC) AS revenue_rank
FROM category_rev
ORDER BY revenue DESC;

-- 3. Regional & Channel Performance Breakdown
SELECT
    c.region,
    f.sales_channel,
    COUNT(DISTINCT f.order_id) AS orders,
    COUNT(DISTINCT f.customer_id) AS active_customers,
    ROUND(SUM(f.net_revenue), 2) AS revenue,
    ROUND(SUM(f.net_revenue) / COUNT(DISTINCT f.order_id), 2) AS avg_order_value
FROM fact_sales f
JOIN dim_customers c ON f.customer_id = c.customer_id
GROUP BY c.region, f.sales_channel
ORDER BY revenue DESC;

-- 4. Customer RFM Base Metrics + NTILE(5) Scoring
WITH customer_rfm AS (
    SELECT
        f.customer_id,
        c.customer_name,
        c.region,
        CAST(julianday((SELECT MAX(date_key) FROM fact_sales)) - julianday(MAX(f.date_key)) AS INTEGER) AS recency_days,
        COUNT(DISTINCT f.order_id) AS frequency,
        ROUND(SUM(f.net_revenue), 2) AS monetary
    FROM fact_sales f
    JOIN dim_customers c ON f.customer_id = c.customer_id
    GROUP BY f.customer_id, c.customer_name, c.region
)
SELECT
    customer_id,
    customer_name,
    region,
    recency_days,
    frequency,
    monetary,
    NTILE(5) OVER (ORDER BY recency_days DESC) AS r_score,
    NTILE(5) OVER (ORDER BY frequency ASC) AS f_score,
    NTILE(5) OVER (ORDER BY monetary ASC) AS m_score
FROM customer_rfm
ORDER BY monetary DESC;
