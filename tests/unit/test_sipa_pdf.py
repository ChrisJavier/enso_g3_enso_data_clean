import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile


@unittest.skipUnless(find_spec("pymupdf"), "Requiere el extra sipa-pdf")
class SipaPdfTests(unittest.TestCase):
    def test_verified_price_replaces_previous_reading_and_survives_native_only_retry(self):
        from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile
        from enso_g3_enso_data_clean.medallion.bronze.infrastructure import sipa_pdf_products
        from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import create_bronze_tables, insert_raw_file

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "bronce.sqlite"
            create_bronze_tables(database)
            source = RawFile("pdf-1", "sipa_pdf", "enero.pdf", "pdf", "abc", None, [])
            insert_raw_file(database, source)
            initial = {"pagina": 1, "provincia": "AZUAY", "actual": "2350", "estado_lectura": "revisar_formato"}
            verified = dict(initial, actual="23.50", estado_lectura="candidato", lectura_original=["-", "2350"])

            def read_rows(db, reader, *, source_file):
                self.assertEqual(source_file, source.file_id)
                yield 3, verified if reader else initial

            def load(tessdata):
                return sipa_pdf_products.store_product_rows(database, {source.file_id}, root, "*.zip", tessdata)

            with patch.object(sipa_pdf_products, "positioned_candidates", side_effect=read_rows):
                self.assertEqual(load(None)["productos_insertados"], 1)
                self.assertEqual(load(root)["productos_actualizados"], 1)
                self.assertEqual(load(None)["productos_actualizados"], 0)
                self.assertEqual(load(root)["productos_actualizados"], 0)
            with closing(sqlite3.connect(database)) as db:
                (status, payload), = db.execute("SELECT extraction_status, payload_json FROM raw_records")
            self.assertEqual(status, "candidato")
            self.assertEqual(json.loads(payload), verified)

    def test_quality_threshold_is_inclusive_for_each_metric(self):
        from collections import Counter
        from scripts.validate_sipa_pdf import quality_status

        for rows_ok, prices_ok, expected in (
            (90, 90, "aprobado"), (89, 100, "revision"), (100, 89, "revision")
        ):
            counts = Counter(rows=100, prices=100, rows_ok=rows_ok, prices_ok=prices_ok)
            self.assertEqual(quality_status(counts), expected)
        self.assertEqual(quality_status(Counter(rows=10, rows_ok=10)), "sin_evaluar")

    def test_pages_provenance_and_idempotence(self):
        import pymupdf
        from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf import extract_bulletins

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db = root / "test.sqlite"
            with pymupdf.open() as doc:
                doc.new_page().insert_text((20, 40), "Precio mayorista")
                doc.new_page()
                pdf = doc.tobytes()
            with ZipFile(root / "boletines.zip", "w") as bundle:
                for year in (2025, 2026):
                    bundle.writestr(f"{year}/enero.pdf", pdf)
                bundle.writestr("notas.txt", "nota")
            totals = extract_bulletins(root, "*.zip", db)
            self.assertEqual((totals["pdf"], totals["paginas_insertadas"], totals["paginas_sin_texto"]), (2, 4, 2))
            self.assertEqual(extract_bulletins(root, "*.zip", db)["ya_cargados"], 2)
            with closing(sqlite3.connect(db)) as con:
                rows = con.execute("SELECT page_number, extraction_status, payload_json FROM raw_records").fetchall()
            self.assertEqual(len(rows), 4)
            first = [json.loads(payload) for page, status, payload in rows if page == 1 and status == "extracted"]
            self.assertEqual({p["member"] for p in first}, {"2025/enero.pdf", "2026/enero.pdf"})
            self.assertTrue(all(p["words"][0][4] == "Precio" for p in first))
            # Simula la salida del OCR para verificar la actualización de páginas ya cargadas.
            (root / "spa.traineddata").touch()
            with patch("enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_ocr.table_words",
                       return_value=([[1, 2, 3, 4, "precio", 0, 0, 0]], "native+ocr")) as ocr:
                self.assertEqual(extract_bulletins(root, "*.zip", db, tessdata=root)["paginas_ocr"], 4)
                self.assertEqual(extract_bulletins(root, "*.zip", db, tessdata=root)["paginas_ocr"], 0)
                self.assertEqual(ocr.call_count, 4)
            with closing(sqlite3.connect(db)) as con:
                payloads = [json.loads(r[0]) for r in con.execute("SELECT payload_json FROM raw_records")]
            self.assertEqual(len(payloads), 4)
            self.assertTrue(all("words" in p and p["table_words"][0][4] == "precio" for p in payloads))
