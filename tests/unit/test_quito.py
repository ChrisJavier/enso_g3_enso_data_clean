import csv
import json
import unittest
from io import StringIO
from pathlib import Path
from zipfile import ZipFile

from enso_g3_enso_data_clean.medallion.bronze.infrastructure.quito import extract
from enso_g3_enso_data_clean.medallion.gold.domain.ambato_monthly import monthly_prices
from enso_g3_enso_data_clean.medallion.gold.domain.quito_monthly import observations


class QuitoTests(unittest.TestCase):
    def test_monthly_quotes_preserve_variety_and_ignore_uncertain_dates(self):
        first = dict(original_name="SEMANA DEL 3 AL 7 DE AGOSTO 2026.pdf", folder_year="2026",
                     folder_month="8", printed_date=None, product="Arroz rico", variety="RICO",
                     grade="GRANDE", packaging="Saco", weight_kg="50", price="$10,00",
                     previous_price="50", extraction_status="extracted")
        second = dict(first, original_name="PRECIOS 11-08-2026.pdf", printed_date="11/8/2026", price="20")
        rows = [first, first, second, dict(second, printed_date="12/8/2026"),
                dict(first, folder_year="2025"), dict(second, extraction_status="review_ocr")]
        prices, counts = monthly_prices(observations(rows), "QUITO MMQ-EP", "PICHINCHA", "QUITO", prefix="MMDMQ")
        self.assertEqual((counts["repeticiones"], counts["fecha_invalida"], counts["en_revision"]), (1, 2, 1))
        self.assertEqual([(p.prefix, p.prod_name, p.avg_price_usd, p.avg_price_usd_per_kg) for p in prices],
                         [("MMDMQ", "Arroz rico grande", 15, 0.3)])

    def test_current_and_previous_prices_keep_their_columns(self):
        archive = Path(__file__).resolve().parents[2] / "data/raw/src/mmdmq/mmdmq_25-26.zip"
        with ZipFile(archive) as bundle:
            entries = csv.DictReader(StringIO(bundle.read("manifest.csv").decode("utf-8-sig")))
            entry = next(e for e in entries if "12-10-2025" in e["archivo"])
            pdf = extract(bundle.read(entry["archivo"]), archive, entry, "test", Path("."))
        prices = [r for r in pdf.records if r.extraction_method == "mmdmq_price"]
        first = json.loads(prices[0].payload_json)
        self.assertEqual((first["product"], first["previous_price"], first["price"]),
                         ("ACELGA FORDHOOK", "2", "2,00"))
        self.assertEqual(first["printed_date"], "12/10/2025")
        self.assertEqual(len({r.page_number for r in prices}), int(entry["paginas"]))
        for record in prices:
            row = json.loads(record.payload_json)
            if row.get("previous_price") and not row.get("price"):
                self.assertEqual(record.extraction_status, "review")
