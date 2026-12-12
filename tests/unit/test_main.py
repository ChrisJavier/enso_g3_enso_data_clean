import json
import os
import sqlite3
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import Workbook

from enso_g3_enso_data_clean.medallion import pipeline
from enso_g3_enso_data_clean.medallion.pipeline import run_pipeline
from enso_g3_enso_data_clean.medallion.silver.infrastructure.sipa import SIPA_HEADERS


class RunPipelineTests(unittest.TestCase):
    def test_runs_steps_in_order(self) -> None:
        execution_order: list[str] = []

        def first_step() -> None:
            execution_order.append("first")

        def second_step() -> None:
            execution_order.append("second")

        run_pipeline((first_step, second_step))

        self.assertEqual(execution_order, ["first", "second"])

    def test_main_extracts_sipa_workbook_and_bulletin_into_same_bronze(self) -> None:
        import pymupdf

        with TemporaryDirectory() as directory, ExitStack() as stack:
            stack.callback(os.chdir, Path.cwd())
            os.chdir(directory)
            workbook = Workbook()
            workbook.active.title = "Mercados"
            workbook.active.append(SIPA_HEADERS)
            workbook.active.append((2026, 1, "Mayorista", "Mercado", "AZUAY", "CUENCA",
                                    "Papa", "Malla", 1, "kg", 5.0, 5.0))
            workbook.save("precios.xlsx")
            workbook.close()
            Path("boletines").mkdir()
            with pymupdf.open() as document, ZipFile("boletines/prueba.zip", "w") as archive:
                page = document.new_page(width=840, height=595)
                page.insert_text((20, 40), "Enero 2026 segunda quincena")
                for x, province, months, values in (
                    (0, "AZUAY", ("Diciembre", "Enero"), ("23.50", "-")),
                    (280, "GUAYAS", ("Noviembre", "Diciembre"), ("23.50", "2350")),
                ):
                    for dx, y, label in (
                        (140, 110, province), (45, 130, "Producto"),
                        (177, 130, months[0]), (235, 130, months[1]),
                        (45, 148, "Tomate (caja)"), (181, 148, "2.00"), (239, 148, "3.00"),
                        (45, 164, "Papa Superchola (qq)"), (181, 164, values[0]), (239, 164, values[1]),
                    ):
                        page.insert_text((x + dx, y), label, fontsize=8)
                document.fullcopy_page(0)
                archive.writestr("2026/01_enero.pdf", document.tobytes())
            Path("tessdata").mkdir()
            Path("tessdata/spa.traineddata").touch()
            Path("config").mkdir()
            Path("config/inec_geography.ini").write_text("[inec_geography]\ncatalog_year=2025\n", encoding="utf-8")
            Path("config/sipa.ini").write_text(
                f"[sipa]\nurl = {Path('precios.xlsx').resolve().as_uri()}\nheader_row = 1\n"
                "[price_sheets]\nMercados = mercados.csv\n"
                "[sipa_pdf]\narchive_dir = boletines\narchive_pattern = prueba.zip\n"
                "tessdata = tessdata\nworkers = 1\n"
                "[sqlite]\npath = prueba.sqlite\n"
                "[domain]\nsource_table = tool_sipa_prices\nprefix = sipa\n",
                encoding="utf-8",
            )
            for step in ("populate_inec_geography", "populate_market_prices",
                         "populate_domain_time", "populate_noaa_enso"):
                stack.enter_context(patch.object(pipeline, step))

            pipeline.main()
            prices_query = """
                SELECT record_id, extracted_at, page_number, row_number, extraction_status, payload_json
                FROM raw_records WHERE extraction_method='sipa_pdf_price' ORDER BY record_id
            """
            with closing(sqlite3.connect("prueba.sqlite")) as db:
                first_load = db.execute(prices_query).fetchall()
            pipeline.main()

            with closing(sqlite3.connect("prueba.sqlite")) as db:
                sources = db.execute(
                    "SELECT source, count(*) FROM raw_files JOIN raw_records USING (file_id) "
                    "GROUP BY source ORDER BY source"
                ).fetchall()
                tool_rows = db.execute("SELECT product FROM tool_sipa_prices").fetchall()
                self.assertEqual(db.execute(prices_query).fetchall(), first_load)
                pdf_rows = db.execute("""
                    SELECT raw_record_id, product, previous_price, current_price, reading_status, period_status
                    FROM tool_sipa_pdf_prices ORDER BY raw_record_id
                """).fetchall()
                expected = []
                for rid, _, _, _, status, payload in first_load:
                    row = json.loads(payload)
                    expected.append((rid, row["producto"], row["anterior"], row["actual"], status, row["estado_periodo"]))
                self.assertEqual(pdf_rows, expected)
                self.assertEqual(pipeline.load_sipa_pdf_tool(Path("prueba.sqlite")), 0)
                db.execute("UPDATE raw_records SET payload_json=json_set(payload_json, '$.actual', '12.30') "
                           "WHERE record_id=?", (first_load[0][0],))
                db.commit()
                self.assertEqual(pipeline.load_sipa_pdf_tool(Path("prueba.sqlite")), 1)
                self.assertEqual(db.execute("SELECT current_price FROM tool_sipa_pdf_prices WHERE raw_record_id=?",
                                            (first_load[0][0],)).fetchone(), ("12.30",))
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(sources, [("sipa", 1), ("sipa_pdf", 6)])
            self.assertEqual(tool_rows, [("Papa",)])
            self.assertEqual(len(first_load), 4)
            for _, _, page_number, row_number, status, encoded in first_load:
                row = json.loads(encoded)
                self.assertEqual((row_number, row["pagina"], row["producto"], row["presentacion"]),
                                 (2, page_number, "Papa Superchola", "qq"))
                self.assertEqual(row["anterior"], "23.50")
                if row["provincia"] == "AZUAY":
                    self.assertEqual((row["actual"], status, row["estado_periodo"]), ("-", "candidato", "coincide"))
                else:
                    self.assertEqual((row["provincia"], row["actual"], status, row["estado_periodo"]),
                                     ("GUAYAS", "2350", "revisar_formato", "revisar_periodo"))
                self.assertNotIn("table_word_method", row)


if __name__ == "__main__":
    unittest.main()
