import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.bronze.infrastructure.inec_reports import load_inec_reports_bronze
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import create_bronze_tables
from enso_g3_enso_data_clean.medallion.silver.infrastructure.inec_reports import load_inec_reports_tool
from enso_g3_enso_data_clean.medallion.gold.domain.inec_monthly import monthly_prices
from enso_g3_enso_data_clean.medallion.gold.domain.market_price_dimensions import MarketPriceDimensions
from enso_g3_enso_data_clean.medallion.gold.domain.markets import canonical_market_name


class InecReportsTests(unittest.TestCase):
    def test_bolivar_header_and_sipa_label_share_market_in_carchi(self):
        row = dict(file_id="a", market="", province=None, canton=None, market_type=None,
                   product="Col", packaging=None, quantity=None, unit_of_measure="kg",
                   survey_date_text=None, survey_date_spss=13631932800,
                   price_usd=0.15, price_usd_per_kg=None)
        header = dict(row, market="Mercado: Bolivar", survey_date_spss=None)
        carchi = dict(row, market="Bolívar-Carchi", province="Carchi", canton="Bolívar",
                      survey_date_spss=None, survey_date_text="06/10/2014", price_usd_per_kg=0.25)
        prices, _ = monthly_prices([header, row, carchi])
        dims = MarketPriceDimensions(2025, {}, {"CARCHI": "04", "BOLIVAR": "02"}, {("04", "BOLIVAR"): "0402"})
        self.assertEqual(len(prices), 2)
        for price in prices:
            fact = dims.resolve(price)
            self.assertEqual((fact.province_code, fact.canton_code), ("04", "0402"))
            self.assertEqual(canonical_market_name(fact.market_name), "MERCADO DE BOLÍVAR (CARCHI)")

    def test_monthly_mean_counts_each_day_once_and_keeps_report_boundaries(self):
        row = dict(file_id="a", market="Cuenca - EL ARENAL", province="AZUAY", canton="CUENCA",
                   market_type="MAYORISTA", product="Aguacate Fuerte", packaging="Cartón",
                   quantity=16, unit_of_measure="Libra", survey_date_text="06/10/2014",
                   survey_date_spss=None, price_usd=14.0, price_usd_per_kg=1.92)
        next_day = dict(row, survey_date_text="07/10/2014", price_usd=16.0, price_usd_per_kg=2.2)
        header = dict(row, market="Mercado: Cuenca - EL ARENAL", survey_date_text=None)
        kg_row = dict(row, file_id="b", market="", product="Col", survey_date_spss=13631932800,
                      survey_date_text=None, packaging=None, unit_of_measure="kg", quantity=None,
                      price_usd=0.15, price_usd_per_kg=None)
        result, counts = monthly_prices([row, row, next_day, header, kg_row, dict(header,file_id="b"), kg_row])
        self.assertEqual(counts["sin_mercado_o_producto"], 1)
        self.assertEqual(len(result), 2)
        avocado, cabbage = result
        self.assertEqual((avocado.avg_price_usd, avocado.avg_price_usd_per_kg), (15, 2.06))
        self.assertEqual((cabbage.province, cabbage.avg_price_usd, cabbage.avg_price_usd_per_kg),
                         ("AZUAY", None, 0.15))

    def test_cases_and_spss_types_survive_repeated_load(self):
        archive = Path(__file__).resolve().parents[2] / "data/raw/src/inec/inec_14.zip"
        with TemporaryDirectory() as directory:
            database = Path(directory) / "bronce.sqlite"
            create_bronze_tables(database)
            self.assertEqual(load_inec_reports_bronze(database, archive, "inec_2014"), 356)
            self.assertEqual(load_inec_reports_bronze(database, archive, "inec_2014"), 0)
            self.assertEqual(load_inec_reports_tool(database, "inec_2014"), 356)
            self.assertEqual(load_inec_reports_tool(database, "inec_2014"), 0)
            with closing(sqlite3.connect(database)) as db:
                counts = db.execute("""
                    SELECT filename, COUNT(*), MIN(row_number), MAX(row_number)
                    FROM raw_records JOIN raw_files USING (file_id) WHERE source='inec_2014'
                    GROUP BY filename ORDER BY filename
                """).fetchall()
                payload, = db.execute("""
                    SELECT payload_json FROM raw_records JOIN raw_files USING (file_id)
                    WHERE filename='Rep_Pre_Prod_X_MercSPSS.sav' AND row_number=1
                """).fetchone()
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                first = db.execute("""
                    SELECT raw_record_id, survey_date_spss, market, numeric_presentation, survey_date_text
                    FROM tool_inec_prices JOIN raw_records ON record_id=raw_record_id
                    WHERE report_filename='Rep_Pre_Prod_X_MercSPSS.sav' AND row_number=1
                """).fetchone()
                self.assertEqual(first[1:], (13631932800, "", None, None))
                db.execute("UPDATE raw_records SET payload_json=json_set(payload_json,'$.values[0]','Mercado A') "
                           "WHERE record_id=?", (first[0],))
                db.commit()
                self.assertEqual(load_inec_reports_tool(database, "inec_2014"), 1)
                self.assertEqual(db.execute("SELECT market FROM tool_inec_prices WHERE raw_record_id=?",
                                            (first[0],)).fetchone(), ("Mercado A",))
            self.assertEqual(counts, [
                ("Rep_Ana_Pre_Prod_X_MercSPSSFINAL.sav", 76, 1, 76),
                ("Rep_Pre_Prod_X_MercSPSS.sav", 227, 1, 227),
                ("Rep_Precios_Mercados_X_TomaSPSS.sav", 53, 1, 53),
            ])
            row = json.loads(payload)
            fields = dict(zip(row["headers"], row["values"], strict=True))
            self.assertEqual(fields["mercado"], "")
            self.assertIsNone(fields["Presentación"])
            self.assertEqual(fields["FechaInvestigación"], 13631932800)
            self.assertEqual(row["formats"]["FechaInvestigación"], "DATE11")
