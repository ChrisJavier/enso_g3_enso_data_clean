import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import create_domain_dimensions
from enso_g3_enso_data_clean.medallion.gold.infrastructure.market_prices import create_market_prices_table
from enso_g3_enso_data_clean.medallion.gold.infrastructure.markets import market_resolver


class MarketDimensionTests(unittest.TestCase):
    def test_resolve_quito_variants_without_creating_extra_markets(self):
        with TemporaryDirectory() as folder:
            database = Path(folder) / "markets.sqlite"
            create_domain_dimensions(database)
            with closing(sqlite3.connect(database)) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("INSERT INTO dom_dim_province(catalog_year,province_code,province_name) VALUES(2025,'17','PICHINCHA')")
                resolve = market_resolver(db)
                names = ("Mercado Mayorista de Quito", "Quito - Mercado Mayorista", "Mcdo. May. de Quito",
                         "MMQ EP", "MMQEP", "Quito MMQ-EP", "mercado mayorsita de quito",
                         "Mercado Mayorista del Sur de Quito", "Mercado Mayorista Quito (MMQ-EP)")
                self.assertEqual(len({resolve(n, 2025, "17") for n in names}), 1)
                for unknown in ("Quito", "Mercado Central de Quito", "Mercado Mayorista de Quitos"):
                    with self.assertRaises(ValueError):
                        resolve(unknown, 2025, "17")
                self.assertEqual(db.execute("SELECT count(*) FROM dom_dim_market").fetchone(), (1,))

    def test_migrate_old_names_without_losing_prices_or_assigning_a_provincial_quote(self):
        with TemporaryDirectory() as folder:
            database = Path(folder) / "prices.sqlite"
            create_domain_dimensions(database)
            with closing(sqlite3.connect(database)) as db, db:
                db.execute("INSERT INTO dom_dim_province(catalog_year,province_code,province_name) VALUES(2025,'23','SANTO DOMINGO')")
                db.execute("""CREATE TABLE dom_market_prices(id INTEGER PRIMARY KEY,time_id,market_name,
                           market_type,prefix,catalog_year,province_code,canton_code,prod_name,packaging,
                           quantity,unit_of_measure,avg_price_usd,avg_price_usd_per_kg)""")
                db.executemany("""INSERT INTO dom_market_prices(id,market_name,catalog_year,province_code)
                                  VALUES(?,?,2025,'23')""",
                               [(11,"STO. DOMINGO"), (12,"SANTO DOMINGO DE LOS TSACHILAS"), (13,None)])
            create_market_prices_table(database)
            create_market_prices_table(database)
            with closing(sqlite3.connect(database)) as db:
                rows = db.execute("SELECT id,market_id FROM dom_market_prices ORDER BY id").fetchall()
                self.assertEqual([r[0] for r in rows], [11,12,13])
                self.assertIsNotNone(rows[0][1])
                self.assertEqual(rows[0][1], rows[1][1])
                self.assertIsNone(rows[2][1])
                self.assertEqual(db.execute("SELECT market_name FROM dom_dim_market").fetchall(),
                                 [("MERCADO MAYORISTA DE SANTO DOMINGO DE LOS TSÁCHILAS",)])
                self.assertNotIn("market_name", [r[1] for r in db.execute("PRAGMA table_info(dom_market_prices)")])
