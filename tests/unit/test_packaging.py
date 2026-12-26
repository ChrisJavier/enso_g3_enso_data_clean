import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.gold.domain.ambato_monthly import monthly_prices
from enso_g3_enso_data_clean.medallion.gold.domain.packaging import normalize_packaging, presentation
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import create_domain_dimensions
from enso_g3_enso_data_clean.medallion.gold.infrastructure.packaging import migrate_packaging, packaging_resolver


class PackagingTests(unittest.TestCase):
    def test_conversion_and_evidence(self):
        self.assertEqual(presentation("Quintal", 100, "Libra").weight_kg, 45.359)
        self.assertEqual(presentation("Caja", 10, "KG").weight_lb, 22.046)
        self.assertEqual(presentation("KG", 1.05, "KG").packaging, "VENTA POR PESO")
        self.assertEqual(presentation("Quintal", 5, "kg", "MMAMB").weight_kg, 5)
        self.assertIsNone(presentation("Quintal", prefix="MMAMB").weight_lb)
        nominal = presentation("Quintal", prefix="SIPA_PDF")
        self.assertEqual((nominal.weight_lb, nominal.is_approximate), (100, 1))
        sack = presentation("Saco aprox. 32,21 lb")
        self.assertEqual((sack.packaging, sack.quantity, sack.unit_of_measure, sack.is_approximate),
                         ("SACO", 32.21, "LIBRA", 1))
        eggs = presentation("Cubeta (30 unidades)")
        self.assertEqual((eggs.packaging, eggs.unit_count, eggs.weight_kg), ("CUBETA", 30, None))
        with self.assertRaises(ValueError):
            presentation("Caja", 10, "UNIDADES")

    def test_split_historical_packaging_by_quantity(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE dom_dim_packaging(packaging_id INTEGER PRIMARY KEY, packaging TEXT UNIQUE);
                INSERT INTO dom_dim_packaging VALUES (1,'SACO');
                CREATE TABLE dom_market_prices(time_id, packaging_id INTEGER NOT NULL
                    REFERENCES dom_dim_packaging(packaging_id), quantity REAL, unit_of_measure TEXT);
                INSERT INTO dom_market_prices VALUES (1,1,45,'LIBRA'),(2,1,60,'LIBRA'),(3,1,45,'LIBRA');
            """)
            for _ in range(2):
                migrate_packaging(db, {r[1] for r in db.execute("PRAGMA table_info(dom_market_prices)")})
            self.assertEqual(db.execute("""SELECT quantity, weight_kg, count(*) FROM dom_market_prices
                JOIN dom_dim_packaging USING(packaging_id) GROUP BY quantity ORDER BY quantity""").fetchall(),
                [(45, 20.412, 2), (60, 27.216, 1)])
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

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
