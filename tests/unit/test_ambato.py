import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.bronze.infrastructure.ambato import load_ambato_bronze
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import create_bronze_tables
from enso_g3_enso_data_clean.medallion.silver.infrastructure.ambato import load_ambato_tool
from enso_g3_enso_data_clean.medallion.gold.domain.ambato_monthly import monthly_prices


class AmbatoTests(unittest.TestCase):
    def test_monthly_prices_respect_days_and_weights(self):
        first = dict(register_date="2026-11-04", product="Papa Súper Chola", packaging="Saco",
                     weight_kg="10", price="20", extraction_status="extracted")
        second = dict(first, register_date="2026-11-05", price="30")
        conflict = dict(first, register_date="2026-11-06", price="99")
        rows = [first, first, second, conflict, dict(conflict, price="98"), dict(first, weight_kg="0"),
                dict(second, weight_kg=None), dict(second, extraction_status="review", price="1000")]
        prices, counts = monthly_prices(rows, "AMBATO EP-EMA", "TUNGURAHUA", "AMBATO")
        self.assertEqual(counts["repeticiones"], 1)
        self.assertEqual(counts["dias_serie_con_conflicto"], 1)
        self.assertEqual([(p.prod_name,p.quantity,p.avg_price_usd,p.avg_price_usd_per_kg) for p in prices],
                         [("PAPA SUPERCHOLA",10,25,2.5), ("PAPA SUPERCHOLA",None,25,None)])

    def test_daily_tables_and_continuation_are_preserved_on_retry(self):
        archive = Path(__file__).resolve().parents[2] / "data/raw/src/mmamb/mmamb_26.zip"
        with TemporaryDirectory() as temp:
            db_path = Path(temp) / "test.sqlite"
            create_bronze_tables(db_path)
            totals = load_ambato_bronze(db_path, archive, "manifest.csv")
            self.assertEqual((totals["pdf"], totals["pages"], totals["prices"]), (37, 38, 2996))
            self.assertEqual(load_ambato_bronze(db_path, archive, "manifest.csv")["inserted"], 0)
            self.assertEqual(load_ambato_tool(db_path), totals["prices"])
            self.assertEqual(load_ambato_tool(db_path), 0)
            with closing(sqlite3.connect(db_path)) as db:
                rid, = db.execute("SELECT raw_record_id FROM tool_mmamb_prices "
                                  "WHERE register_date='2026-09-03' LIMIT 1").fetchone()
                db.execute("UPDATE raw_records SET payload_json=json_set(payload_json, '$.weight_kg', NULL), "
                           "extraction_status='review' WHERE record_id=?", (rid,))
                db.commit()
                self.assertEqual(load_ambato_tool(db_path), 1)
                self.assertEqual(db.execute("SELECT weight_kg, extraction_status FROM tool_mmamb_prices "
                                            "WHERE raw_record_id=?", (rid,)).fetchone(), (None, "review"))
                def price(day, n):
                    page, raw = db.execute("""
                        SELECT page_number,payload_json FROM raw_records JOIN raw_files USING(file_id)
                        WHERE filename=? AND row_number=? AND extraction_method='mmamb_price'
                    """, (f"precios-{day}.pdf", n)).fetchone()
                    return page, json.loads(raw)
                _, empty = price("2026-09-02", 15)
                self.assertEqual((empty["weight_kg"], empty["price"]), (None, "1.4"))
                _, zero = price("2026-09-02", 5)
                self.assertEqual((zero["weight_kg"], zero["price"]), ("0", "200"))
                page, last = price("2026-11-05", 158)
                self.assertEqual((page, last["product"], last["price"]), (2, "Zanahoria Amarilla", "12"))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
