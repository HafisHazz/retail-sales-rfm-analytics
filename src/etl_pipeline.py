"""ETL pipeline that audits, cleans, and loads retail transactions into a SQLite star schema."""

from __future__ import annotations

import csv
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DIR = BASE_DIR / "data" / "processed"
SCHEMA_PATH = BASE_DIR / "sql" / "schema.sql"
DEFAULT_DB_PATH = BASE_DIR / "data" / "retail_warehouse.db"


@dataclass
class AuditMetrics:
    raw_rows: int = 0
    duplicates_removed: int = 0
    missing_customer_dropped: int = 0
    non_positive_qty_dropped: int = 0
    date_formats_normalized: int = 0
    channel_names_standardized: int = 0
    clean_rows_loaded: int = 0


def normalize_date(raw_value: str) -> tuple[str, bool]:
    """Parse ISO or DD/MM/YYYY date strings into ISO YYYY-MM-DD."""
    cleaned = raw_value.strip()
    for fmt, was_non_iso in (("%Y-%m-%d", False), ("%d/%m/%Y", True), ("%m/%d/%Y", True)):
        try:
            parsed = datetime.strptime(cleaned, fmt).date()
            return parsed.isoformat(), was_non_iso
        except ValueError:
            continue
    raise ValueError(f"Unsupported date format: {raw_value!r}")


def standardize_channel(raw_channel: str) -> tuple[str, bool]:
    """Normalize sales channel casing and surrounding whitespace."""
    mapping = {
        "web store": "Web Store",
        "mobile app": "Mobile App",
        "retail pos": "Retail POS",
        "b2b direct": "B2B Direct",
    }
    stripped = raw_channel.strip()
    normalized = mapping.get(stripped.lower(), stripped.title())
    return normalized, normalized != raw_channel


def run_etl(
    raw_dir: Path = RAW_DIR,
    db_path: Path = DEFAULT_DB_PATH,
    processed_dir: Path = PROCESSED_DIR,
) -> AuditMetrics:
    """Clean raw CSV files and populate the star-schema SQLite warehouse."""
    metrics = AuditMetrics()
    processed_dir.mkdir(parents=True, exist_ok=True)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with (raw_dir / "customers.csv").open(encoding="utf-8") as f:
        customers = list(csv.DictReader(f))
    valid_customers = {c["customer_id"] for c in customers}

    with (raw_dir / "products.csv").open(encoding="utf-8") as f:
        products = list(csv.DictReader(f))
    product_cost_map = {p["product_id"]: float(p["unit_cost"]) for p in products}

    seen_keys: set[tuple[str, str, str]] = set()
    cleaned_rows: list[dict[str, object]] = []
    dates_seen: set[str] = set()

    with (raw_dir / "retail_transactions.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            metrics.raw_rows += 1
            cid = row["customer_id"].strip()
            if not cid or cid not in valid_customers:
                metrics.missing_customer_dropped += 1
                continue

            qty = int(row["quantity"])
            if qty <= 0:
                metrics.non_positive_qty_dropped += 1
                continue

            order_id = row["order_id"].strip()
            pid = row["product_id"].strip()
            dedup_key = (order_id, cid, pid)
            if dedup_key in seen_keys:
                metrics.duplicates_removed += 1
                continue
            seen_keys.add(dedup_key)

            date_key, date_fixed = normalize_date(row["order_date"])
            if date_fixed:
                metrics.date_formats_normalized += 1

            channel, channel_fixed = standardize_channel(row["sales_channel"])
            if channel_fixed:
                metrics.channel_names_standardized += 1

            unit_price = float(row["unit_price"])
            discount_rate = float(row["discount_rate"])
            gross_rev = round(qty * unit_price, 2)
            net_rev = round(gross_rev * (1.0 - discount_rate), 2)
            cogs = round(qty * product_cost_map[pid], 2)
            gross_profit = round(net_rev - cogs, 2)

            dates_seen.add(date_key)
            cleaned_rows.append({
                "order_id": order_id,
                "date_key": date_key,
                "customer_id": cid,
                "product_id": pid,
                "sales_channel": channel,
                "quantity": qty,
                "unit_price": unit_price,
                "discount_rate": discount_rate,
                "gross_revenue": gross_rev,
                "net_revenue": net_rev,
                "cogs": cogs,
                "gross_profit": gross_profit,
            })

    metrics.clean_rows_loaded = len(cleaned_rows)

    clean_csv = processed_dir / "clean_retail_transactions.csv"
    if cleaned_rows:
        with clean_csv.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(cleaned_rows[0].keys()))
            writer.writeheader()
            writer.writerows(cleaned_rows)

    audit_path = processed_dir / "data_quality_audit.json"
    audit_path.write_text(json.dumps(asdict(metrics), indent=2), encoding="utf-8")

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.executemany(
            "INSERT INTO dim_customers VALUES (?, ?, ?, ?, ?)",
            [
                (c["customer_id"], c["customer_name"], c["region"], c["channel_preferred"], c["signup_date"])
                for c in customers
            ],
        )
        conn.executemany(
            "INSERT INTO dim_products VALUES (?, ?, ?, ?, ?)",
            [
                (p["product_id"], p["product_name"], p["category"], p["sub_category"], float(p["unit_cost"]))
                for p in products
            ],
        )
        date_rows = []
        for dk in sorted(dates_seen):
            dt = datetime.strptime(dk, "%Y-%m-%d").date()
            quarter = (dt.month - 1) // 3 + 1
            dow = dt.strftime("%A")
            date_rows.append((dk, dt.year, quarter, dt.month, dt.strftime("%Y-%m"), dow, int(dt.weekday() >= 5)))
        conn.executemany("INSERT INTO dim_date VALUES (?, ?, ?, ?, ?, ?, ?)", date_rows)

        conn.executemany(
            """
            INSERT INTO fact_sales (
                order_id, date_key, customer_id, product_id, sales_channel,
                quantity, unit_price, discount_rate, gross_revenue, net_revenue, cogs, gross_profit
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["order_id"], r["date_key"], r["customer_id"], r["product_id"], r["sales_channel"],
                    r["quantity"], r["unit_price"], r["discount_rate"], r["gross_revenue"],
                    r["net_revenue"], r["cogs"], r["gross_profit"],
                )
                for r in cleaned_rows
            ],
        )
        conn.commit()
    finally:
        conn.close()

    return metrics


if __name__ == "__main__":
    result = run_etl()
    print(json.dumps(asdict(result), indent=2))
