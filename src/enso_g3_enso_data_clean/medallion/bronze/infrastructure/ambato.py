"""Lectura de registros diarios del Mercado Mayorista de Ambato."""

import csv
import json
import logging
import re
from bisect import bisect_right
from collections import Counter
from datetime import date
from hashlib import sha256
from io import StringIO
from pathlib import Path
from zipfile import ZipFile

from ..entities import RawRecord
from .sipa_pdf import read_bulletin
from .sqlite import insert_raw_file


HEADERS = ("Nº", "PRODUCTO", "PRESENTACIÓN", "PESO", "PRECIOS")
MONTHS = "ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE".split()


def price_rows(words, starts):
    """Usa los números impresos para delimitar filas y los encabezados para ubicar celdas."""
    anchors = sorted((w[1], int(w[4])) for w in words if abs(w[0]-starts[0]) < 1 and w[4].isdigit())
    if not anchors:
        raise ValueError("Página sin filas numeradas")
    heights = [y for y, _ in anchors]
    cells = [[[], [], [], []] for _ in anchors]
    for x, y, _, _, text, *_ in sorted(words, key=lambda w: (w[1], w[0])):
        index = bisect_right(heights, y + 0.6) - 1
        column = bisect_right(starts, x + 0.6) - 1
        if index >= 0 and column >= 1:
            cells[index][column-1].append((y, text))
    for (_, number), fields in zip(anchors, cells, strict=True):
        values = []
        for field in fields:
            parts = []
            for i, (y, text) in enumerate(field):
                if i:
                    parts.append("\n" if y-field[i-1][0] > 1 else " ")
                parts.append(text)
            values.append("".join(parts) if parts else None)
        yield number, dict(zip(("product", "packaging", "weight_kg", "price"), values, strict=True))


def load_ambato_bronze(database: Path, archive: Path, manifest: str):
    totals = Counter()
    with ZipFile(archive) as bundle:
        entries = list(csv.DictReader(StringIO(bundle.read(manifest).decode("utf-8-sig"))))
        pdfs = [n for n in bundle.namelist() if n.lower().endswith(".pdf")]
        if not pdfs or sorted(pdfs) != sorted(r["archivo"] for r in entries) or len(set(pdfs)) != len(pdfs):
            raise ValueError(f"El inventario PDF difiere de {manifest} en {archive}")
        for entry in entries:
            member = entry["archivo"]
            content = bundle.read(member)
            checksum = sha256(content).hexdigest()
            if checksum != entry["sha256"]:
                raise ValueError(f"SHA-256 incorrecto en {member}")
            origin = json.dumps([archive.name, member, checksum]).encode()
            fid = "mmamb:" + sha256(origin).hexdigest()
            pdf = read_bulletin(content, archive.name, member, checksum, fid, source="mmamb")
            if len(pdf.records) != int(entry["paginas"]):
                raise ValueError(f"Cantidad de páginas inesperada en {member}")
            prices = []
            starts = None
            for page in pdf.records:
                data = json.loads(page.payload_json)
                words = data["words"]
                if page.page_number == 1:
                    match = re.search(r"FECHA DE REGISTRO:\s*\w+,\s*(\d+) DE (\w+) DE (\d{4})", data["text"], re.I)
                    if not match:
                        raise ValueError(f"Fecha de registro ilegible en {member}")
                    day, month, year = match.groups()
                    printed = date(int(year), MONTHS.index(month.upper())+1, int(day)).isoformat()
                    header = next((w for w in words if w[4] == HEADERS[0]), None)
                    labels = {w[4]: w[0] for w in words if header and abs(w[1]-header[1]) < 1}
                    if not set(HEADERS).issubset(labels):
                        raise ValueError(f"Cabecera desconocida en {member}")
                    starts = [labels[h] for h in HEADERS]
                for number, fields in price_rows(words, starts):
                    if number != len(prices) + 1:
                        raise ValueError(f"Numeración inesperada en {member}, página {page.page_number}: {number}")
                    status = "extracted" if fields["product"] and fields["price"] and printed == entry["fecha"] else "review"
                    payload = dict(archive=archive.name, member=member, source_url=entry["url_origen"],
                                   register_date=printed, date_text=match[0], manifest_date=entry["fecha"], **fields)
                    prices.append(RawRecord(
                        record_id=f"{fid}:{page.page_number}:price:{number}", file_id=fid,
                        page_number=page.page_number, row_number=number, extracted_at=page.extracted_at,
                        payload_json=json.dumps(payload, ensure_ascii=False), extraction_method="mmamb_price",
                        extraction_status=status,
                    ))
            totals.update(pdf=1, pages=len(pdf.records), prices=len(prices))
            pdf.records.extend(prices)
            totals["inserted"] += insert_raw_file(database, pdf)
    logging.getLogger(__name__).info("Bronce Ambato | %s", dict(totals))
    return totals
