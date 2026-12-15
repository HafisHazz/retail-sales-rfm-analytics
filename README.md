# Retail Sales & RFM Customer Analytics

End-to-end **Data Analytics & BI Engineering** project demonstrating data quality auditing, star-schema data modeling, advanced SQL analytics (CTEs, `LAG`, `RANK`, `NTILE`, window aggregations), RFM customer segmentation, quarterly cohort retention, and an interactive executive HTML dashboard.

## Architecture

```mermaid
flowchart LR
    A["Raw Retail CSVs (dirty dates, nulls, duplicates)"] --> B["Python ETL & Data Quality Audit"]
    B --> C["SQLite Star Schema Warehouse (dim_*, fact_sales)"]
    C --> D["SQL CTE & Window Function Queries"]
    C --> E["RFM Scoring & Cohort Retention Engine"]
    E --> F["Interactive BI Dashboard (HTML) & Executive Summary (MD)"]
```

## Key Features
- **Automated Data Cleaning & Auditing:** Deduplicates order lines, drops orphan/returned transactions, standardizes mixed date formats (`YYYY-MM-DD` & `DD/MM/YYYY`), normalizes sales channel labels, and exports `data_quality_audit.json`.
- **Star Schema Data Warehouse:** Models `fact_sales` with `dim_customers`, `dim_products`, and `dim_date` for fast analytical slicing.
- **SQL Analytics Suite (`sql/analytics_queries.sql`):** Monthly MoM revenue growth, Pareto category cumulative share, regional/channel AOV, and RFM quintile queries.
- **RFM & Cohort Engine:** Classifies customers into *Champions*, *Loyal Customers*, *Recent / Promising*, *At Risk*, *Need Attention*, and *Hibernating* segments alongside quarterly retention tracking.
- **Zero-Dependency Core:** Runs cleanly on Python 3.10+ standard library (`sqlite3`, `csv`, `json`).

## Quick Start

```bash
# 1. Generate reproducible raw retail dataset
python scripts/generate_dataset.py

# 2. Run ETL pipeline & populate Star Schema warehouse
python -m src.etl_pipeline

# 3. Compute RFM/Cohort analytics & render interactive dashboard
python -m src.rfm_cohort_analysis

# 4. Run unit tests
python -m unittest discover -s tests -v
```

Open `reports/retail_dashboard.html` in any browser to explore the interactive executive dashboard.

## Project Structure
```
retail-sales-rfm-analytics/
├── data/raw/                   # Generated raw CSVs (customers, products, transactions)
├── reports/                    # Generated HTML BI dashboard & Markdown summary
├── scripts/generate_dataset.py # Deterministic dataset generator with realistic anomalies
├── sql/
│   ├── schema.sql              # Star schema DDL
│   └── analytics_queries.sql   # CTEs, Window functions, Pareto & RFM SQL
├── src/
│   ├── etl_pipeline.py         # Cleaning, validation, and warehouse loading
│   └── rfm_cohort_analysis.py  # RFM segmentation, cohorts, and dashboard rendering
└── tests/test_pipeline.py      # End-to-end automated unit tests
```
