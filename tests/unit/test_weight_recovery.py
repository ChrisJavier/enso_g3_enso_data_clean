import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.gold.domain.weight_recovery import Reference, WeightPolicy, estimate
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import create_domain_dimensions
from enso_g3_enso_data_clean.medallion.gold.infrastructure.market_prices import create_market_prices_table
from enso_g3_enso_data_clean.medallion.gold.infrastructure.packaging import packaging_resolver
from enso_g3_enso_data_clean.medallion.gold.infrastructure.weight_recovery import recover_weights


class WeightRecoveryTests(unittest.TestCase):
    def test_cutoff_precedence_and_thresholds(self):
        def sample(weights, prefix="MMAMB"):
            return [Reference(202501+i, prefix, w, w, "KG") for i, w in enumerate(weights)]

        def match(rows):
            return estimate(rows, 202510, "MMAMB", WeightPolicy())

        self.assertIsNone(match(sample([10]*9) + [Reference(202511, "MMAMB", 10, 10, "KG")]))
        self.assertIsNone(match(sample([10]*8 + [10.1]*2)))
        self.assertIsNone(match(sample([10]*9 + [20])))
        other = sample([15]*10, "SIPA")
        result = match(sample([10]*9 + [11]) + other)
        self.assertEqual(result[0].kg, 10)
        self.assertEqual(result[1:], ("HISTORICAL_MATCH", 0.9, 10, 202510, "MMAMB"))
        self.assertEqual(match(other)[1], "CROSS_SOURCE_MATCH")

    def test_recovery_reversible_without_cascades_or_new_prices(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.sqlite"
            create_domain_dimensions(path)
            create_market_prices_table(path)
            with closing(sqlite3.connect(path)) as db, db:
                resolve = packaging_resolver(db)
                sack = resolve("SACO")
                known = resolve("SACO", 10, "KG")
                # Claves sintéticas para aislar la selección de mercado y producto.
                db.executemany("""INSERT INTO dom_market_prices
                    (time_id,prefix,market_id,product_id,packaging_id,catalog_year,province_code,canton_code)
                    VALUES (?,?,?,?,?,2025,'18','1801')""", [
                    (202501, "SIPA", 1, 1, known), (202502, "SIPA", 1, 1, known),
                    (202503, "MMAMB", 1, 1, sack), (202504, "MMAMB", 1, 1, sack),
                    (202503, "MMAMB", 2, 1, sack), (202503, "MMAMB", 1, 2, sack),
                    (202503, "MMAMB", 1, 1, resolve("CAJA")),
                ])
                db.execute("""INSERT INTO dom_market_prices(prefix,packaging_id,avg_price_usd_per_kg)
                              VALUES ('INEC_2014',?,0.15)""", (resolve(None, None, "KG"),))
            policy = WeightPolicy(min_references=2)
            for _ in range(2):
                stats = recover_weights(path, policy)
                self.assertEqual(stats, {"CROSS_SOURCE_MATCH": 2, "DIRECT_PRICE_PER_KG": 1, "NO_WEIGHT": 3})
            with closing(sqlite3.connect(path)) as db, db:
                rows = db.execute("""SELECT quantity, reference_count, confidence_score, avg_price_usd_per_kg
                    FROM dom_market_prices_detail WHERE source_packaging_id IS NOT NULL ORDER BY id""").fetchall()
                self.assertEqual(rows, [(10, 2, 1, None), (10, 2, 1, None), (1, 0, None, 0.15)])
                db.execute("DELETE FROM dom_market_prices WHERE time_id=202501")
            self.assertEqual(recover_weights(path, policy)["NO_WEIGHT"], 5)
