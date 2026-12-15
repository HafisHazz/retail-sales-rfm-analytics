"""Generate a deterministic, realistic raw retail dataset with intentional data quality anomalies."""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"

REGIONS = ["Abu Dhabi", "Dubai", "Sharjah", "Riyadh", "Doha"]
CHANNELS = ["Web Store", "Mobile App", "Retail POS", "B2B Direct"]

PRODUCTS = [
    ("PRD-101", "Smart Fitness Watch Pro", "Electronics", "Wearables", 210.0, 349.0),
    ("PRD-102", "Noise-Cancelling Headphones", "Electronics", "Audio", 165.0, 299.0),
    ("PRD-103", "4K USB-C Docking Station", "Electronics", "Accessories", 95.0, 179.0),
    ("PRD-104", "Ergonomic Mesh Office Chair", "Home & Office", "Furniture", 310.0, 549.0),
    ("PRD-105", "Standing Desk Converter", "Home & Office", "Furniture", 180.0, 329.0),
    ("PRD-106", "LED Monitor Light Bar", "Home & Office", "Lighting", 34.0, 69.0),
    ("PRD-107", "Espresso Bean Grinder", "Kitchen Appliances", "Coffee", 82.0, 149.0),
    ("PRD-108", "Digital Air Fryer 6L", "Kitchen Appliances", "Cooking", 110.0, 199.0),
    ("PRD-109", "Insulated Travel Tumbler", "Lifestyle", "Drinkware", 14.0, 34.0),
    ("PRD-110", "Modular Tech Backpack", "Lifestyle", "Travel", 48.0, 95.0),
    ("PRD-111", "Organic Cotton Bedding Set", "Home & Living", "Bedding", 65.0, 135.0),
    ("PRD-112", "Smart Air Purifier HEPA", "Home & Living", "Appliances", 140.0, 259.0),
]

FIRST_NAMES = [
    "Amina", "Tariq", "Layla", "Omar", "Zara", "Khalid", "Noor", "Faisal",
    "Mariam", "Rashed", "Huda", "Sami", "Reem", "Yousef", "Salma", "Nadia",
]
LAST_NAMES = [
    "Al-Mansoor", "Al-Hashemi", "Rahman", "Siddiqui", "Al-Nuaimi", "Farooq",
    "Al-Suwaidi", "Khoury", "Malik", "Al-Mazrouei", "Haddad", "Aziz",
]


def generate_raw_retail_data(output_path: Path | None = None, seed: int = 42) -> dict[str, int]:
    """Generate customers and raw transactional CSVs with realistic dirty records."""
    rng = random.Random(seed)
    tx_path = output_path or (RAW_DIR / "retail_transactions.csv")
    tx_path.parent.mkdir(parents=True, exist_ok=True)
    cust_path = tx_path.parent / "customers.csv"
    prod_path = tx_path.parent / "products.csv"

    start_date = date(2025, 1, 1)
    customers = []
    for idx in range(1, 241):
        cid = f"CUST-{idx:04d}"
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
        region = rng.choices(REGIONS, weights=[28, 34, 15, 13, 10])[0]
        pref_channel = rng.choice(CHANNELS)
        signup = start_date + timedelta(days=rng.randint(0, 240))
        customers.append((cid, name, region, pref_channel, signup.isoformat()))

    with cust_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["customer_id", "customer_name", "region", "channel_preferred", "signup_date"])
        writer.writerows(customers)

    with prod_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["product_id", "product_name", "category", "sub_category", "unit_cost", "list_price"])
        writer.writerows(PRODUCTS)

    rows = []
    order_seq = 10001
    # Skew purchase frequency so top ~20% customers buy often (realistic RFM distribution)
    vip_customers = [c[0] for c in customers[:45]]
    regular_customers = [c[0] for c in customers[45:]]

    for _ in range(1650):
        order_seq += 1
        order_id = f"ORD-{order_seq}"
        is_vip = rng.random() < 0.48
        cid = rng.choice(vip_customers if is_vip else regular_customers)
        signup_str = next(c[4] for c in customers if c[0] == cid)
        signup_dt = date.fromisoformat(signup_str)
        max_days = max(1, (date(2025, 12, 31) - signup_dt).days)
        order_dt = signup_dt + timedelta(days=rng.randint(0, max_days))

        # Electronics and Home & Office carry higher purchase weight (Pareto effect)
        prod = rng.choices(
            PRODUCTS,
            weights=[18, 16, 12, 15, 11, 7, 6, 5, 3, 3, 2, 2],
        )[0]
        channel = rng.choices(CHANNELS, weights=[38, 30, 20, 12])[0]
        qty = rng.choices([1, 2, 3, 4], weights=[58, 25, 11, 6])[0]
        discount = rng.choices([0.0, 0.05, 0.10, 0.15], weights=[55, 20, 15, 10])[0]

        # Introduce realistic anomalies in ~5% of records
        anomaly = rng.random()
        date_str = order_dt.isoformat()
        channel_dirty = channel
        cid_dirty = cid
        qty_dirty: int | str = qty

        if anomaly < 0.012:
            cid_dirty = ""  # missing customer ID
        elif anomaly < 0.025:
            qty_dirty = -1  # returned / cancelled negative quantity
        elif anomaly < 0.040:
            channel_dirty = f"  {channel.lower()}  "  # inconsistent casing & whitespace
        elif anomaly < 0.052:
            date_str = order_dt.strftime("%d/%m/%Y")  # alternate date format

        rows.append([
            order_id,
            date_str,
            cid_dirty,
            prod[0],
            channel_dirty,
            qty_dirty,
            f"{prod[5]:.2f}",
            f"{discount:.2f}",
        ])

    # Inject 24 exact duplicate rows to test deduplication
    for dup in rng.sample(rows[:500], 24):
        rows.append(list(dup))

    rng.shuffle(rows)
    with tx_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "order_id", "order_date", "customer_id", "product_id",
            "sales_channel", "quantity", "unit_price", "discount_rate",
        ])
        writer.writerows(rows)

    return {
        "customers": len(customers),
        "products": len(PRODUCTS),
        "raw_transactions": len(rows),
    }


if __name__ == "__main__":
    stats = generate_raw_retail_data()
    print(f"Generated raw dataset: {stats}")
