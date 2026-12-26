import sqlite3
import unittest

from enso_g3_enso_data_clean.medallion.gold.domain.ambato_monthly import monthly_prices
from enso_g3_enso_data_clean.medallion.gold.domain.products import normalize_product
from enso_g3_enso_data_clean.medallion.gold.infrastructure.products import migrate_product_names, product_resolver


class ProductTests(unittest.TestCase):
    def test_reviewed_product_groups(self):
        groups = {
            "ARVEJA QUANTUM": ("Arveja cuantiun", "Arveja tierna en vaina quantum"),
            "FREJOL CARGA BELLO": ("Frejol tierno en vaina carga bello rojo", "Frejol tierno en vaina cargabello"),
            "GUINEO SEDA": ("Plátano seda",),
            "NARANJILLA PALORA": ("Naranjilla roja Palora",),
            "PAPA BOLONA": ("Papa uvilla o bolona",),
            "PAPA CECILIA": ("Papa leona blanca o Cecilia",),
            "PAPA FRIPAPA": ("Papa fripapa redonda",),
            "PAPA GABRIELA": ("Papa Gabriela (semichola)",),
            "PLATANO MAQUEÑO": ("Verde maqueno",),
            "FREJOL BOLA ROJO GEMA": ("Frejol bola roja o gema", "Frejol tierno en vaina bola roja o gema",
                                      "Frejol tierno en vaina bola rojo gema"),
            "LIMON MAYER": ("Limón Meyer", "Limón Meyer grande", "Limón Meyer parejo"),
            "PAPA PUTZA": ("Papa Puzda",),
            "PAPAYA CAMILA": ("Papaya Camilla", "Papaya Camila alargada grande", "Papaya Camilla redonda grande"),
            "CANTALOUP CHAUPI": ("Xsss cantaloup chaupi",),
        }
        for expected, variants in groups.items():
            for value in (*variants, expected):
                with self.subTest(value=value):
                    self.assertEqual(normalize_product(value), expected)
        for other in ("FREJOL BOLA ROJA", "LIMON SUTIL", "PAPAYA HAWAIANA GRANDE", "MELON CANTALOUP GRANDE"):
            self.assertEqual(normalize_product(other), other)

    def test_aliases_and_distinct_varieties(self):
        for value, expected in (
            ("  Papas súper-chola ", "PAPA SUPERCHOLA"),
            ("Pina md2 grandes", "PIÑA MD2 GRANDE"),
            ("piña md2 grande", "PIÑA MD2 GRANDE"),
            ("cebolla paitena", "CEBOLLA PAITEÑA"),
            ("fresa", "FRUTILLA"),
            ("   ", None), (None, None),
        ):
            self.assertEqual(normalize_product(value), expected)
            self.assertEqual(normalize_product(expected), expected)
        names = ["Papa chola", "Papa superchola", "Papa superchola pequeña",
                 "Papa superchola grande", "Manzana nacional", "Manzana importada"]
        self.assertEqual(len(set(map(normalize_product, names))), len(names))

    def test_aliases_merge_before_daily_deduplication_and_monthly_average(self):
        row = dict(register_date="2026-01-01", product="Pina MD2", packaging="CAJA",
                   weight_kg="2", price="4", extraction_status="extracted")
        rows = [row, dict(row, product="PIÑA MD2"),
                dict(row, register_date="2026-01-02", price="8")]
        prices, counts = monthly_prices(rows, "QUITO", "PICHINCHA", "QUITO", prefix="MMDMQ")
        self.assertEqual(counts["repeticiones"], 1)
        self.assertEqual([(p.prod_name, p.avg_price_usd, p.avg_price_usd_per_kg)
                          for p in prices], [("PIÑA MD2", 6, 3)])

    def test_legacy_names_share_one_stable_id(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE dom_dim_product(product_id INTEGER PRIMARY KEY,prod_name TEXT UNIQUE);
            CREATE TABLE dom_market_prices(time_id INTEGER,prod_name TEXT);
            INSERT INTO dom_market_prices VALUES (202601,'Papa super chola'),(202602,'PAPA SUPERCHOLA');
        """)
        for _ in range(2):
            columns = {r[1] for r in db.execute("PRAGMA table_info(dom_market_prices)")}
            migrate_product_names(db, columns)
        key = product_resolver(db)("papas súper-chola")
        self.assertEqual(db.execute("SELECT * FROM dom_dim_product").fetchall(), [(key, "PAPA SUPERCHOLA")])
        self.assertEqual(db.execute("SELECT * FROM dom_market_prices ORDER BY time_id").fetchall(),
                         [(202601, key), (202602, key)])
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
