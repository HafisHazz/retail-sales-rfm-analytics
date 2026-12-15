"""Automated tests for the Retail Sales ETL pipeline and RFM/Cohort analytics."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from scripts.generate_dataset import generate_raw_retail_data
from src.etl_pipeline import run_etl
from src.rfm_cohort_analysis import assign_rfm_segment, compute_analytics, render_reports


class TestRetailPipeline(unittest.TestCase):
    def test_end_to_end_etl_and_rfm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            raw_dir = tmp_path / "raw"
            processed_dir = tmp_path / "processed"
            reports_dir = tmp_path / "reports"
            db_path = tmp_path / "warehouse.db"

            gen_stats = generate_raw_retail_data(output_path=raw_dir / "retail_transactions.csv", seed=42)
            self.assertEqual(gen_stats["customers"], 240)
            self.assertGreater(gen_stats["raw_transactions"], 1650)

            audit = run_etl(raw_dir=raw_dir, db_path=db_path, processed_dir=processed_dir)
            self.assertGreater(audit.duplicates_removed, 0)
            self.assertGreater(audit.missing_customer_dropped, 0)
            self.assertGreater(audit.non_positive_qty_dropped, 0)
            self.assertGreater(audit.clean_rows_loaded, 1500)

            conn = sqlite3.connect(db_path)
            fact_count = conn.execute("SELECT COUNT(*) FROM fact_sales").fetchone()[0]
            conn.close()
            self.assertEqual(fact_count, audit.clean_rows_loaded)

            analytics = compute_analytics(db_path=db_path)
            self.assertGreater(analytics["kpis"]["total_revenue"], 0)
            self.assertTrue(len(analytics["rfm_segments"]) >= 3)
            self.assertAlmostEqual(
                sum(c["share_pct"] for c in analytics["categories"]),
                100.0,
                delta=0.5,
            )

            md_path, html_path = render_reports(analytics, reports_dir=reports_dir)
            self.assertTrue(md_path.exists())
            self.assertTrue(html_path.exists())

    def test_rfm_segment_mapping(self) -> None:
        self.assertEqual(assign_rfm_segment(5, 5, 5), "Champions")
        self.assertEqual(assign_rfm_segment(1, 4, 4), "At Risk")
        self.assertEqual(assign_rfm_segment(1, 1, 1), "Hibernating")


if __name__ == "__main__":
    unittest.main()
