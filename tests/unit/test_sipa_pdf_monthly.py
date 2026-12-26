import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.gold.domain.sipa_pdf_monthly import monthly_prices
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import create_domain_dimensions
from enso_g3_enso_data_clean.medallion.gold.infrastructure.market_prices import create_market_prices_table
from enso_g3_enso_data_clean.medallion.gold.infrastructure.sipa_pdf_monthly import load_pdf_monthly_prices
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import create_bronze_tables
from enso_g3_enso_data_clean.medallion.silver.infrastructure.sipa_pdf import load_sipa_pdf_tool


from enso_g3_enso_data_clean.medallion.gold.infrastructure.packaging import packaging_resolver


def quote(half, column, price, **extra):
    return dict(dict(year=2022, month="enero", province="AZUAY", product="Papa Súper Chola",
                     packaging="qq", reading_status="candidato", period_status="coincide",
                     fortnight=half, current_column=column, current_price=price, previous_price="99.99"), **extra)


class MonthlyPdfPricesTests(unittest.TestCase):
    def test_two_halves_and_reprints(self):
        first = quote("primera", "eneroq1", "1.01")
        second = quote("segunda", "eneroq2", "1,02", packaging="gq")
        values, stats = monthly_prices([first, first, second, second])
        self.assertEqual([str(value) for value in values.values()], ["1.015"])
        self.assertEqual(stats["reimpresiones_iguales"], 2)
        same = dict(second, current_price="1.01")
        self.assertEqual([str(v) for v in monthly_prices([first, same])[0].values()], ["1.01"])
        self.assertEqual(monthly_prices([first, same])[1]["promedios_dos_quincenas"], 1)
        for unusable in (dict(second, packaging="Saco aprox. 45 lb"), dict(second, current_price="-"),
                         dict(second, period_status="revisar_periodo"), dict(second, reading_status="revisar_formato"),
                         dict(second, current_column="febreroq2"), dict(second, province="GUAYAS")):
            self.assertFalse(monthly_prices([first, unusable])[0])
        self.assertFalse(monthly_prices([first, second, dict(second, current_price="2.00")])[0])
        self.assertFalse(monthly_prices([first, dict(second, product="Papa chola")])[0])

    def test_monthly_close_and_transactional_refresh(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "prices.sqlite"
            create_bronze_tables(path)
            load_sipa_pdf_tool(path)
            create_domain_dimensions(path)
            create_market_prices_table(path)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("INSERT INTO raw_files(file_id,source,filename,file_type,sha256) "
                           "VALUES ('bulletin','sipa_pdf','enero.pdf','pdf','sample')")
                db.execute("INSERT INTO dom_dim_province (catalog_year,province_code,province_name) VALUES (2025,'01','AZUAY')")
                db.execute("INSERT INTO dom_market_prices(prefix,packaging_id) VALUES ('SIPA',?)",
                           (packaging_resolver(db)("SACO"),))
                for rid, row in enumerate([quote("primera","eneroq1","33.00"), quote("segunda","enero","31.80")]):
                    row["raw_record_id"] = str(rid)
                    db.execute("INSERT INTO raw_records(record_id,file_id,payload_json,extracted_at,"
                               "extraction_method,extraction_status) VALUES (?,'bulletin','{}','2022-02-01',"
                               "'sipa_pdf_price','candidato')", (str(rid),))
                    db.execute(f"INSERT INTO tool_sipa_pdf_prices ({','.join(row)}) VALUES ({','.join(':'+k for k in row)})", row)
            def facts():
                with closing(sqlite3.connect(path)) as db:
                    return db.execute("SELECT id,time_id,province_code,avg_price_usd FROM dom_market_prices "
                                      "WHERE prefix='SIPA_PDF'").fetchall()
            self.assertEqual(load_pdf_monthly_prices(path, 2025)["cierres_publicados"], 1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT prefix,packaging FROM dom_market_prices_detail ORDER BY prefix").fetchall(),
                                 [("SIPA", "SACO"), ("SIPA_PDF", "QUINTAL")])
            (rid, period, province, price), = facts()
            self.assertEqual((period, province, price), (202201,"01",31.8))
            self.assertEqual(load_pdf_monthly_prices(path, 2025)["insertados_o_actualizados"], 0)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE tool_sipa_pdf_prices SET current_price='30.50' WHERE raw_record_id='1'")
            load_pdf_monthly_prices(path, 2025)
            self.assertEqual(facts(), [(rid,period,province,30.5)])
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE tool_sipa_pdf_prices SET period_status='revisar_periodo' WHERE raw_record_id='1'")
            self.assertEqual(load_pdf_monthly_prices(path, 2025)["retirados"], 1)
            self.assertFalse(facts())
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT prefix FROM dom_market_prices").fetchall(), [("SIPA",)])
