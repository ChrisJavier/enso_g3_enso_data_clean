"""Lectura de palabras y coordenadas para tablas SIPA nativas o rasterizadas."""

import json
from contextlib import closing
from sqlite3 import connect

import pymupdf


def table_words(page, tessdata):
    native = page.get_text("words")
    # Si una imagen ocupa una zona importante sin palabras nativas, leerla por OCR.
    for image in page.get_image_info():
        box = pymupdf.Rect(image["bbox"]) & page.rect
        if box.get_area() < 0.20 * page.rect.get_area():
            continue
        inside = sum(box.contains(pymupdf.Point((w[0]+w[2])/2, (w[1]+w[3])/2)) for w in native)
        if inside < 12:
            layer = page.get_textpage_ocr(language="spa", tessdata=str(tessdata), dpi=300, full=False)
            return page.get_text("words", textpage=layer), "native+ocr"
    return native, "native"


def enrich_pages(database, file_id, content, tessdata):
    """Añade evidencia OCR al registro original, en una transacción por boletín."""
    count = 0
    with closing(connect(database, timeout=60)) as db, db:
        pending = db.execute("""
            SELECT record_id, page_number, payload_json FROM raw_records
            WHERE file_id=? AND extraction_method='pymupdf_native'
              AND json_extract(payload_json, '$.table_word_method') IS NULL
            ORDER BY page_number
        """, (file_id,)).fetchall()
        if not pending:
            return 0
        updates = []
        with pymupdf.open(stream=content, filetype="pdf") as doc:
            for record_id, number, encoded in pending:
                payload = json.loads(encoded)
                words, method = table_words(doc[number - 1], tessdata)
                payload["table_word_method"] = method
                if method == "native+ocr":
                    payload["table_words"] = words
                    count += 1
                updates.append((json.dumps(payload, ensure_ascii=False, separators=(",", ":")), record_id))
        db.executemany("UPDATE raw_records SET payload_json=? WHERE record_id=? "
                       "AND json_extract(payload_json,'$.table_word_method') IS NULL", updates)
    return count
