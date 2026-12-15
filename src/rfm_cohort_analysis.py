"""RFM Customer Segmentation, Cohort Retention, and Executive BI Dashboard Generator."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "retail_warehouse.db"
REPORTS_DIR = BASE_DIR / "reports"
PROCESSED_DIR = BASE_DIR / "data" / "processed"


def assign_rfm_segment(r: int, f: int, m: int) -> str:
    """Map 1-5 R/F/M scores to standard business customer segments."""
    if r >= 4 and f >= 4 and m >= 4:
        return "Champions"
    if r >= 3 and f >= 3 and m >= 3:
        return "Loyal Customers"
    if r >= 4 and f <= 2:
        return "Recent / Promising"
    if r <= 2 and f >= 3:
        return "At Risk"
    if r <= 2 and f <= 2 and m <= 2:
        return "Hibernating"
    return "Need Attention"


def score_quintiles(values: list[float], reverse: bool = False) -> list[int]:
    """Assign 1-5 quintile scores deterministically for any numeric metric."""
    n = len(values)
    if n == 0:
        return []
    indexed = sorted(enumerate(values), key=lambda x: x[1], reverse=reverse)
    scores = [1] * n
    for rank, (orig_idx, _) in enumerate(indexed):
        bucket = min(5, int((rank * 5) / n) + 1)
        scores[orig_idx] = bucket
    return scores


def compute_analytics(db_path: Path = DEFAULT_DB_PATH) -> dict[str, object]:
    """Query the star schema and compute KPIs, category Pareto, RFM segments, and cohorts."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        kpi_row = conn.execute(
            """
            SELECT
                COUNT(DISTINCT order_id) AS total_orders,
                COUNT(DISTINCT customer_id) AS active_customers,
                SUM(quantity) AS total_units,
                ROUND(SUM(net_revenue), 2) AS total_revenue,
                ROUND(SUM(gross_profit), 2) AS total_profit,
                ROUND(SUM(gross_profit) * 100.0 / NULLIF(SUM(net_revenue), 0), 2) AS profit_margin_pct,
                ROUND(SUM(net_revenue) / COUNT(DISTINCT order_id), 2) AS avg_order_value
            FROM fact_sales
            """
        ).fetchone()

        monthly = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    d.month_label,
                    COUNT(DISTINCT f.order_id) AS orders,
                    ROUND(SUM(f.net_revenue), 2) AS revenue,
                    ROUND(SUM(f.gross_profit), 2) AS profit
                FROM fact_sales f
                JOIN dim_date d ON f.date_key = d.date_key
                GROUP BY d.month_label
                ORDER BY d.month_label
                """
            ).fetchall()
        ]

        categories = [
            dict(r)
            for r in conn.execute(
                """
                WITH cat AS (
                    SELECT
                        p.category,
                        COUNT(DISTINCT f.order_id) AS orders,
                        ROUND(SUM(f.net_revenue), 2) AS revenue,
                        ROUND(SUM(f.gross_profit), 2) AS profit
                    FROM fact_sales f
                    JOIN dim_products p ON f.product_id = p.product_id
                    GROUP BY p.category
                )
                SELECT
                    category,
                    orders,
                    revenue,
                    profit,
                    ROUND(revenue * 100.0 / SUM(revenue) OVER (), 2) AS share_pct
                FROM cat
                ORDER BY revenue DESC
                """
            ).fetchall()
        ]

        regions = [
            dict(r)
            for r in conn.execute(
                """
                SELECT
                    c.region,
                    COUNT(DISTINCT f.order_id) AS orders,
                    COUNT(DISTINCT f.customer_id) AS customers,
                    ROUND(SUM(f.net_revenue), 2) AS revenue
                FROM fact_sales f
                JOIN dim_customers c ON f.customer_id = c.customer_id
                GROUP BY c.region
                ORDER BY revenue DESC
                """
            ).fetchall()
        ]

        rfm_raw = [
            dict(r)
            for r in conn.execute(
                """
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
                """
            ).fetchall()
        ]

        tx_months = conn.execute(
            """
            SELECT customer_id, SUBSTR(date_key, 1, 7) AS order_month
            FROM fact_sales
            GROUP BY customer_id, SUBSTR(date_key, 1, 7)
            """
        ).fetchall()
    finally:
        conn.close()

    r_scores = score_quintiles([r["recency_days"] for r in rfm_raw], reverse=True)
    f_scores = score_quintiles([r["frequency"] for r in rfm_raw], reverse=False)
    m_scores = score_quintiles([r["monetary"] for r in rfm_raw], reverse=False)

    segment_agg: dict[str, dict[str, float]] = defaultdict(lambda: {"customers": 0, "revenue": 0.0})
    for idx, row in enumerate(rfm_raw):
        seg = assign_rfm_segment(r_scores[idx], f_scores[idx], m_scores[idx])
        row["r_score"] = r_scores[idx]
        row["f_score"] = f_scores[idx]
        row["m_score"] = m_scores[idx]
        row["segment"] = seg
        segment_agg[seg]["customers"] += 1
        segment_agg[seg]["revenue"] += float(row["monetary"])

    total_rfm_rev = sum(v["revenue"] for v in segment_agg.values()) or 1.0
    total_rfm_cust = sum(v["customers"] for v in segment_agg.values()) or 1
    rfm_segments = [
        {
            "segment": seg,
            "customers": int(vals["customers"]),
            "customer_pct": round(vals["customers"] * 100.0 / total_rfm_cust, 1),
            "revenue": round(vals["revenue"], 2),
            "revenue_pct": round(vals["revenue"] * 100.0 / total_rfm_rev, 1),
        }
        for seg, vals in sorted(segment_agg.items(), key=lambda x: x[1]["revenue"], reverse=True)
    ]

    # Cohort retention by first purchase quarter
    cust_months: dict[str, list[str]] = defaultdict(list)
    for row in tx_months:
        cust_months[row["customer_id"]].append(row["order_month"])

    def to_quarter(ym: str) -> str:
        dt = datetime.strptime(ym, "%Y-%m")
        return f"{dt.year}-Q{(dt.month - 1) // 3 + 1}"

    cohorts: dict[str, dict[int, set[str]]] = defaultdict(lambda: defaultdict(set))
    for cid, months in cust_months.items():
        quarters = sorted({to_quarter(m) for m in months})
        first_q = quarters[0]
        fy, fq = int(first_q[:4]), int(first_q[-1])
        for q in quarters:
            qy, qq = int(q[:4]), int(q[-1])
            offset = (qy - fy) * 4 + (qq - fq)
            cohorts[first_q][offset].add(cid)

    cohort_matrix = []
    for cq in sorted(cohorts.keys()):
        base = len(cohorts[cq][0]) or 1
        cohort_matrix.append({
            "cohort": cq,
            "size": base,
            "q0": 100.0,
            "q1": round(len(cohorts[cq][1]) * 100.0 / base, 1) if cq <= "2025-Q3" else None,
            "q2": round(len(cohorts[cq][2]) * 100.0 / base, 1) if cq <= "2025-Q2" else None,
            "q3": round(len(cohorts[cq][3]) * 100.0 / base, 1) if cq <= "2025-Q1" else None,
        })

    return {
        "kpis": dict(kpi_row),
        "monthly": monthly,
        "categories": categories,
        "regions": regions,
        "rfm_segments": rfm_segments,
        "cohorts": cohort_matrix,
        "top_customers": sorted(rfm_raw, key=lambda r: r["monetary"], reverse=True)[:10],
    }


def render_reports(analytics: dict[str, object], reports_dir: Path = REPORTS_DIR) -> tuple[Path, Path]:
    """Write Markdown executive summary and self-contained interactive HTML BI dashboard."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    audit_file = PROCESSED_DIR / "data_quality_audit.json"
    audit = json.loads(audit_file.read_text(encoding="utf-8")) if audit_file.exists() else {}

    kpis = analytics["kpis"]
    cats = analytics["categories"]
    rfm = analytics["rfm_segments"]
    top2_share = round(sum(c["share_pct"] for c in cats[:2]), 1)
    champions = next((s for s in rfm if s["segment"] == "Champions"), {"customer_pct": 0, "revenue_pct": 0})

    summary_md = f"""# Retail Sales & RFM Executive Summary

## Key Performance Indicators
- **Total Net Revenue:** ${kpis['total_revenue']:,.2f}
- **Gross Profit:** ${kpis['total_profit']:,.2f} (**{kpis['profit_margin_pct']}%** margin)
- **Total Orders:** {kpis['total_orders']:,} across **{kpis['active_customers']}** active customers
- **Average Order Value (AOV):** ${kpis['avg_order_value']:,.2f}

## Key Analytical Findings
1. **Pareto Category Concentration:** The top 2 categories (**{cats[0]['category']}** and **{cats[1]['category']}**) generate **{top2_share}%** of total revenue.
2. **RFM Segmentation Impact:** **Champions** represent **{champions['customer_pct']}%** of customers while contributing **{champions['revenue_pct']}%** of revenue.
3. **Data Quality Audit:** Removed **{audit.get('duplicates_removed', 0)}** duplicate lines, dropped **{audit.get('missing_customer_dropped', 0)}** orphan records and **{audit.get('non_positive_qty_dropped', 0)}** return/negative lines, and standardized **{audit.get('date_formats_normalized', 0)}** dates and **{audit.get('channel_names_standardized', 0)}** channel values.
"""
    md_path = reports_dir / "executive_summary.md"
    md_path.write_text(summary_md, encoding="utf-8")

    payload_json = json.dumps(analytics)
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Retail Sales & RFM Analytics Dashboard</title>
<style>
  :root {{ --bg:#0b1120; --card:#111827; --border:#1f2937; --text:#f3f4f6; --muted:#9ca3af; --accent:#38bdf8; --emerald:#10b981; --amber:#f59e0b; }}
  * {{ box-sizing:border-box; margin:0; padding:0; font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif; }}
  body {{ background:var(--bg); color:var(--text); padding:2rem; line-height:1.5; }}
  .wrap {{ max-width:1240px; margin:0 auto; }}
  header {{ display:flex; justify-content:space-between; align-items:flex-end; margin-bottom:2rem; flex-wrap:wrap; gap:1rem; }}
  h1 {{ font-size:1.75rem; font-weight:700; }}
  .sub {{ color:var(--muted); font-size:0.92rem; }}
  .grid-4 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:1rem; margin-bottom:1.5rem; }}
  .grid-2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(420px,1fr)); gap:1.25rem; margin-bottom:1.5rem; }}
  .card {{ background:var(--card); border:1px solid var(--border); border-radius:14px; padding:1.25rem; }}
  .kpi-label {{ color:var(--muted); font-size:0.8rem; text-transform:uppercase; letter-spacing:0.06em; }}
  .kpi-val {{ font-size:1.75rem; font-weight:700; margin-top:0.35rem; color:var(--accent); }}
  .kpi-sub {{ color:var(--emerald); font-size:0.82rem; margin-top:0.2rem; }}
  h2 {{ font-size:1.05rem; margin-bottom:1rem; font-weight:600; }}
  .bar-row {{ margin-bottom:0.75rem; }}
  .bar-meta {{ display:flex; justify-content:space-between; font-size:0.86rem; margin-bottom:0.25rem; }}
  .bar-track {{ height:10px; background:#1f2937; border-radius:999px; overflow:hidden; }}
  .bar-fill {{ height:100%; background:linear-gradient(90deg,#38bdf8,#10b981); border-radius:999px; }}
  .trend {{ display:flex; align-items:flex-end; gap:8px; height:170px; padding-top:1rem; }}
  .trend-col {{ flex:1; display:flex; flex-direction:column; align-items:center; height:100%; justify-content:flex-end; }}
  .trend-bar {{ width:100%; max-width:34px; background:linear-gradient(180deg,#38bdf8,#0284c7); border-radius:6px 6px 0 0; }}
  .trend-lbl {{ font-size:0.68rem; color:var(--muted); margin-top:6px; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.86rem; }}
  th, td {{ text-align:left; padding:0.6rem 0.5rem; border-bottom:1px solid var(--border); }}
  th {{ color:var(--muted); font-weight:600; font-size:0.78rem; text-transform:uppercase; }}
  .pill {{ display:inline-block; padding:0.15rem 0.55rem; border-radius:999px; font-size:0.75rem; background:#0f2942; color:#7dd3fc; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Retail Sales &amp; RFM Customer Analytics</h1>
      <p class="sub">Star Schema Warehouse &bull; SQL CTEs &amp; Window Functions &bull; Cohort &amp; RFM Segmentation</p>
    </div>
    <span class="pill">Data Analyst Portfolio &bull; Hafis Mohamed</span>
  </header>
  <div class="grid-4" id="kpis"></div>
  <div class="grid-2">
    <div class="card"><h2>Monthly Net Revenue Trend</h2><div class="trend" id="trend"></div></div>
    <div class="card"><h2>Category Revenue Share (Pareto)</h2><div id="cats"></div></div>
  </div>
  <div class="grid-2">
    <div class="card"><h2>RFM Customer Segments</h2><table><thead><tr><th>Segment</th><th>Customers</th><th>Share</th><th>Revenue</th></tr></thead><tbody id="rfm"></tbody></table></div>
    <div class="card"><h2>Quarterly Cohort Retention (%)</h2><table><thead><tr><th>Cohort</th><th>Size</th><th>Q0</th><th>Q1</th><th>Q2</th><th>Q3</th></tr></thead><tbody id="cohorts"></tbody></table></div>
  </div>
</div>
<script>
const DATA = {payload_json};
const k = DATA.kpis;
document.getElementById("kpis").innerHTML = [
  ["Net Revenue", "$" + k.total_revenue.toLocaleString(), k.profit_margin_pct + "% Gross Margin"],
  ["Gross Profit", "$" + k.total_profit.toLocaleString(), k.total_units.toLocaleString() + " Units Sold"],
  ["Total Orders", k.total_orders.toLocaleString(), k.active_customers + " Active Customers"],
  ["Avg Order Value", "$" + k.avg_order_value.toLocaleString(), "Multi-Channel Retail"]
].map(([l,v,s]) => `<div class="card"><div class="kpi-label">${{l}}</div><div class="kpi-val">${{v}}</div><div class="kpi-sub">${{s}}</div></div>`).join("");

const maxRev = Math.max(...DATA.monthly.map(m => m.revenue), 1);
document.getElementById("trend").innerHTML = DATA.monthly.map(m => {{
  const h = Math.max(10, Math.round((m.revenue / maxRev) * 130));
  return `<div class="trend-col" title="${{m.month_label}}: $${{m.revenue.toLocaleString()}}"><div class="trend-bar" style="height:${{h}}px"></div><div class="trend-lbl">${{m.month_label.slice(5)}}</div></div>`;
}}).join("");

document.getElementById("cats").innerHTML = DATA.categories.map(c => `
  <div class="bar-row">
    <div class="bar-meta"><span>${{c.category}}</span><span>$${{c.revenue.toLocaleString()}} (${{c.share_pct}}%)</span></div>
    <div class="bar-track"><div class="bar-fill" style="width:${{c.share_pct}}%"></div></div>
  </div>`).join("");

document.getElementById("rfm").innerHTML = DATA.rfm_segments.map(s => `
  <tr><td><strong>${{s.segment}}</strong></td><td>${{s.customers}} (${{s.customer_pct}}%)</td><td>${{s.revenue_pct}}%</td><td>$${{s.revenue.toLocaleString()}}</td></tr>`).join("");

const cell = v => v === null ? "-" : `${{v}}%`;
document.getElementById("cohorts").innerHTML = DATA.cohorts.map(c => `
  <tr><td><strong>${{c.cohort}}</strong></td><td>${{c.size}}</td><td>${{cell(c.q0)}}</td><td>${{cell(c.q1)}}</td><td>${{cell(c.q2)}}</td><td>${{cell(c.q3)}}</td></tr>`).join("");
</script>
</body>
</html>
"""
    html_path = reports_dir / "retail_dashboard.html"
    html_path.write_text(html, encoding="utf-8")
    return md_path, html_path


if __name__ == "__main__":
    results = compute_analytics()
    md_file, html_file = render_reports(results)
    print(f"Generated reports: {md_file}, {html_file}")
