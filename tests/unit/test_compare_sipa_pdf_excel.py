import sqlite3
import unittest
from contextlib import closing

from scripts.compare_sipa_pdf_excel import compare


class CompareSipaPricesTests(unittest.TestCase):
    def test_original_precision_market_channel_and_weight(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE dom_market_prices_detail
                (id, prefix, time_id, province, prod_name, packaging, avg_price_usd)""")
            db.execute("""CREATE TABLE tool_sipa_prices
                (raw_record_id, year, month, province, market_type, market, product, packaging,
                 quantity, unit_of_measure, avg_price_usd)""")
            db.executemany("INSERT INTO dom_market_prices_detail VALUES (?,?,?,?,?,?,?)", [
                (n, "SIPA_PDF", 202201, "AZUAY", "Limon sutil", f"MALLA APROX. {lb} LB", 12.34)
                for n, lb in enumerate((95, 80, 75, 60), start=1)
            ])
            for n, (lb, channel, price) in enumerate([
                (95, "Provincial", 12.34), (95, "Mayorista", 12.3449), (80, "Mayorista", 12.345),
                (75, "Mayorista", 12.3401),
            ], start=1):
                db.execute("INSERT INTO tool_sipa_prices VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                           (n, 2022, "Enero", "Azuay", channel, "Mercado", "Limón Sutil", "Malla", lb, "Libra", price))
            results = {r["id_pdf"]: r for r in compare(db)}
            self.assertEqual(len(results), 4)
            self.assertEqual(results[1]["candidatos_excel"], 2)
            self.assertEqual(results[1]["comparacion"], "exacto")
            self.assertEqual(results[1]["comparacion_mayorista"], "solo_al_centavo")
            self.assertEqual(results[2]["comparacion"], "diferente")
            self.assertEqual(results[3]["comparacion"], "solo_al_centavo")
            self.assertEqual(results[4]["comparacion"], "sin_contraparte")
