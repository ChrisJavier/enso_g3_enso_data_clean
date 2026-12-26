import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.gold.domain.ambato_monthly import monthly_prices
from enso_g3_enso_data_clean.medallion.gold.domain.packaging import normalize_packaging
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import create_domain_dimensions
from enso_g3_enso_data_clean.medallion.gold.infrastructure.packaging import migrate_packaging, packaging_resolver


class PackagingTests(unittest.TestCase):
    def test_commercial_labels(self):
        for label, expected in (("  cajas ", "CAJA"), ("Gavetas", "GAVETA"),
                                ("Unitario", "UNIDAD"), ("Cartón", "CARTON"), ("", None)):
            self.assertEqual(normalize_packaging(label), expected)
        for label in ("CARTON (500 UNIDADES)", "MALLA METALICA", "SACO APROX. 32.2 LB", "SACO APROX. 32.21 LB"):
            self.assertEqual(normalize_packaging(label), label)

    def test_normalize_before_daily_deduplication(self):
        row = dict(product="Papa", packaging="Caja", weight_kg="10", price="5",
                   register_date="2026-01-01", extraction_status="extracted")
        prices, counts = monthly_prices([row, dict(row, packaging="CAJAS"), dict(row, weight_kg="11")],
                                        "QUITO", "PICHINCHA", "QUITO", prefix="MMDMQ")
        self.assertEqual(counts["repeticiones"], 1)
        self.assertEqual({(p.packaging, p.quantity) for p in prices}, {("CAJA", 10), ("CAJA", 11)})

    def test_legacy_labels_and_unspecified(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite"
            create_domain_dimensions(path)
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    PRAGMA foreign_keys=ON;
                    CREATE TABLE dom_market_prices(time_id INTEGER, packaging TEXT);
                    INSERT INTO dom_market_prices VALUES (1,'Gavetas'),(2,'GAVETA'),(3,NULL);
                """)
                for _ in range(2):
                    migrate_packaging(db, {r[1] for r in db.execute("PRAGMA table_info(dom_market_prices)")})
                self.assertEqual(db.execute("""SELECT packaging FROM dom_market_prices
                    JOIN dom_dim_packaging USING(packaging_id) ORDER BY time_id""").fetchall(),
                    [("GAVETA",), ("GAVETA",), ("SIN ESPECIFICAR",)])
                resolve = packaging_resolver(db)
                self.assertEqual(resolve("Gaveta"), resolve("Gavetas"))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
