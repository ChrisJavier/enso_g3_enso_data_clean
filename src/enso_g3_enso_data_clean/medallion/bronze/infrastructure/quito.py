"""Lectura de boletines del Mercado Mayorista de Quito en Bronce."""

import csv
import json
import logging
import re
import unicodedata
from bisect import bisect_right
from collections import Counter
from contextlib import closing
from hashlib import sha256
from io import StringIO
from pathlib import Path
from sqlite3 import connect
from zipfile import ZipFile

import pymupdf

from ..entities import RawRecord
from .sipa_pdf import read_bulletin
from .sqlite import insert_raw_file


STANDARD = ("product", "variety", "grade", "packaging", "weight_kg", "price")
NUMBER = re.compile(r"\$?\s*\d+(?:[.,]\d+)?")
LABELS = {
    "producto": "product", "nombrecompleto": "product", "variedad": "variety",
    "categoria/": "grade", "tamano": "grade", "presentacion": "packaging",
    "pesokg": "weight_kg", "peso(kg)": "weight_kg", "ultimo/": "previous_price",
    "precio": "price",
}


def label(value):
    plain = unicodedata.normalize("NFKD", value.casefold())
    return "".join(c for c in plain if not c.isspace() and not unicodedata.combining(c))


def columns(cells):
    labels = [label(cell) for cell in cells if cell.strip()]
    if not {"producto", "nombrecompleto"}.intersection(labels):
        return None
    fields = []
    printed = None
    for name in labels:
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", name):
            fields.append("price")
            printed = name
        elif name == "categoria":
            fields.append("group" if "nombrecompleto" in labels else "grade")
        else:
            fields.append(LABELS[name])
    return fields, printed


def image_rows(page, tessdata):
    """Reconstruye la cuadrícula escaneada a partir de sus líneas horizontales."""
    import numpy as np

    scale = 2
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
    raster = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    # Las seis columnas de la plantilla ocupan esta fracción del ancho de la página.
    bounds = [x * page.rect.width / 595.28 for x in (35, 128, 249, 333, 446, 498, 560)]
    strip = raster[:, int(bounds[0]*scale)+4:int(bounds[-1]*scale)-4].astype(np.int16)
    score = ((strip[:-4] + strip[4:]) / 2 - strip[2:-2] > 5).mean(axis=1)
    peaks = np.flatnonzero(score > .43) + 2
    groups = np.split(peaks, np.where(np.diff(peaks) > 3)[0]+1)
    edges = [float(g[score[g-2].argmax()])/scale for g in groups if len(g)]
    # Un borde del logotipo puede atravesar una celda del escaneo.
    edges = [edge for i, edge in enumerate(edges) if not (0 < i < len(edges)-1
             and edge-edges[i-1] < 12 and edges[i+1]-edge < 12)]
    ocr = page.get_textpage_ocr(language="spa", tessdata=str(tessdata), dpi=300, full=True)
    words = page.get_text("words", textpage=ocr, sort=True)
    if len(edges) < 3:
        raise ValueError(f"Cuadrícula escaneada ilegible en página {page.number+1}")
    rows = [[[] for _ in STANDARD] for _ in edges[:-1]]
    for x0, y0, x1, y1, word, *_ in words:
        i = bisect_right(edges, (y0+y1)/2)-1
        j = bisect_right(bounds, (x0+x1)/2)-1
        if 0 <= i < len(rows) and 0 <= j < len(STANDARD):
            rows[i][j].append(word)
    past_heading = page.number != 0
    for i, cells in enumerate(rows):
        middle = int(scale * (edges[i] + edges[i+1]) / 2)
        if np.median(strip[middle]) < 100:
            past_heading = True
            continue
        if not past_heading:
            continue
        values = [" ".join(cell) for cell in cells]
        if label(values[0]) == "producto":
            continue
        yield values


def extract(content, archive, entry, fid, tessdata):
    member = entry["archivo"]
    pdf = read_bulletin(content, archive.name, member, entry["sha256"], fid, source="mmdmq")
    if len(pdf.records) != int(entry["paginas"]):
        raise ValueError(f"Páginas distintas del manifiesto en {member}")
    fields, printed, section = STANDARD, None, None
    prices = []
    with pymupdf.open(stream=content, filetype="pdf") as document:
        for source_page, page in zip(pdf.records, document, strict=True):
            native = bool(json.loads(source_page.payload_json)["words"])
            if native:
                rows = ([v for v in row if v is not None]
                        for table in page.find_tables().tables for row in table.extract())
            else:
                rows = image_rows(page, tessdata)
                fields = STANDARD
                section = None
            count = 0
            for cells in rows:
                header = columns(cells) if native else None
                if header:
                    fields, printed = header
                    continue
                filled = [v for v in cells if v.strip()]
                if not filled or all(label(v) in {"precio", "tamano"} for v in filled):
                    continue
                if len(cells) == 1:
                    section = filled[0]
                    continue
                count += 1
                values = dict(zip(fields, cells)) if len(fields) == len(cells) else {}
                price = values.get("price", "").strip()
                status = "extracted" if values.get("product") and NUMBER.fullmatch(price) else "review"
                payload = dict(member=member, archive=archive.name, source_url=entry["url_origen"],
                               original_name=entry["nombre_original"], folder_year=entry["carpeta_anio"],
                               folder_month=entry["carpeta_mes"], printed_date=printed, section=section,
                               reader="native" if native else "ocr", cells=cells, **values)
                prices.append(RawRecord(
                    record_id=f"{fid}:{page.number+1}:price:{count}", file_id=fid,
                    page_number=page.number+1, row_number=count, extracted_at=source_page.extracted_at,
                    payload_json=json.dumps(payload, ensure_ascii=False), extraction_method="mmdmq_price",
                    extraction_status=status if native else "review_ocr",
                ))
            footer_only = native and re.fullmatch(r"\s*Periodo Semana[^\n]+\s+Pág\.\s*\d+\s*",
                                                   page.get_text(), re.IGNORECASE)
            if not count and not footer_only:
                raise ValueError(f"Página sin filas de productos en {member}, página {page.number+1}")
    pdf.records.extend(prices)
    return pdf


def load_quito_bronze(database: Path, archive: Path, manifest: str, tessdata: Path):
    totals = Counter()
    # Cada archivo y sus filas se insertan en una sola transacción.
    with closing(connect(database)) as db:
        existing = {r[0] for r in db.execute("SELECT file_id FROM raw_files WHERE source='mmdmq'")}
    with ZipFile(archive) as bundle:
        entries = list(csv.DictReader(StringIO(bundle.read(manifest).decode("utf-8-sig"))))
        members = [name for name in bundle.namelist() if name.lower().endswith(".pdf")]
        if not members or sorted(members) != sorted(e["archivo"] for e in entries) or len(set(members)) != len(members):
            raise ValueError(f"Inventario PDF incorrecto en {archive}")
        for entry in entries:
            member = entry["archivo"]
            content = bundle.read(member)
            checksum = sha256(content).hexdigest()
            if checksum != entry["sha256"]:
                raise ValueError(f"SHA-256 incorrecto en {member}")
            origin = json.dumps([archive.name, member, checksum]).encode()
            fid = "mmdmq:" + sha256(origin).hexdigest()
            if fid in existing:
                totals["existing_files"] += 1
                continue
            pdf = extract(content, archive, entry, fid, tessdata)
            totals["inserted"] += insert_raw_file(database, pdf)
            totals["files"] += 1
    logging.getLogger(__name__).info("Bronce Quito | %s", dict(totals))
    return totals
