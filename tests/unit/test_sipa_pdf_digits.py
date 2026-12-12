import unittest

import pymupdf

from scripts.sipa_pdf_digits import PageNumberReader, binarized_cell


class TestPrintedDigits(unittest.TestCase):
    def test_binarization_requires_printed_decimal(self):
        with pymupdf.open() as doc:
            page = doc.new_page(width=150, height=90)
            page.insert_text((10, 20), "23.15", fontsize=12)
            page.insert_text((10, 55), "2315", fontsize=12)
            first, second = page.get_text("words")
            self.assertEqual(binarized_cell(page, pymupdf.Rect(first[:4]), 4, 90)[1], 5)
            self.assertIsNone(binarized_cell(page, pymupdf.Rect(second[:4]), 4, 90))

    def test_detects_missing_digit_and_requires_other_cells(self):
        with pymupdf.open() as doc:
            page = doc.new_page(width=200, height=200)
            values = ["22.00", "20.12", "20.31", "32.00", "02.03", "12.32", "09.00", "19.22"]
            for row, value in enumerate(values):
                page.insert_text((13, 16 + 20 * row), value, fontsize=10)
            words = [list(w) for w in page.get_text("words")]
            words[0][4] = "2.00"
            boxes = [words[0][:4]]

            self.assertEqual(PageNumberReader(page, words).read(boxes), "22.00")
            self.assertIsNone(PageNumberReader(page, words[:1]).read(boxes))

    def test_corroboration_requires_other_documents_for_disputed_digits(self):
        with pymupdf.open() as doc:
            page = doc.new_page(width=200, height=100)
            page.insert_text((13, 20), "22.60", fontsize=10)
            page.insert_text((13, 50), "35.24", fontsize=10)
            words = page.get_text("words")
            reader = PageNumberReader(page, words)
            boxes = [words[0][:4]]
            catalog = {
                digit: [(source, mask) for _, mask in patterns for source in ("A", "B")]
                for digit, patterns in reader.examples.items()
            }
            self.assertTrue(reader.corroborate(boxes, "22.60", ["22.50"], catalog, "C"))
            self.assertFalse(reader.corroborate(boxes, "22.60", ["22.50"], catalog, "A"))
