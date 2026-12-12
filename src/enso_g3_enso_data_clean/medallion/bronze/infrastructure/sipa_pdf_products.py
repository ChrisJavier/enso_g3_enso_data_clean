"""Lectura de las filas de precios de los boletines mayoristas del SIPA."""

from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from sqlite3 import connect
from unicodedata import normalize
from zipfile import ZipFile

import pymupdf

from enso_g3_enso_data_clean.medallion.bronze.entities import RawRecord
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_digits import (
    PageNumberReader, binarized_cell, native_digit_catalog,
)
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import insert_raw_records


MONTHS = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()
HEADING = re.compile(r"\b(" + "|".join(MONTHS) + r") (\d{4}) (primera|segunda) quincena\b")
MONTH_COLUMN = re.compile("(" + "|".join(MONTHS) + r")(?:q[12])?")
FAMILIES = {"limon", "papa", "arroz", "pimiento"}
PRICE_METHOD = "sipa_pdf_price"
PROVINCES = ("AZUAY", "GUAYAS", "PICHINCHA")
PRICE = re.compile(r"\d+[.,]\d{2}")
JOINED_LABELS = {
    "papasuper": "papa super",
    "papasuperchola": "papa superchola",
    "limonsutil": "limon sutil",
    "arrozpilado": "arroz pilado",
}


def key(value):
    plain = normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def panel_rows(words, width, panel, province, months, *, keep_label=False, with_boxes=False):
    """Lee por posición bajo los dos encabezados, sin consultar precios de referencia."""
    centers = [((w[0]+w[2])/2, (w[1]+w[3])/2, w[4]) for w in words]
    titles = [(y, x) for x,y,text in centers if key(text)==key(province) and
              panel*width/3 <= x < (panel+1)*width/3
              and any(key(label) == "producto" and 0 < header_y-y < 40 and abs(header_x-x) < width*.15
                      for header_x, header_y, label in centers)]
    if not titles:
        return []
    # Los tres paneles tienen márgenes diferentes. Anclar el borde al título de la provincia.
    center = min(titles)[1]
    region = [(x,y,t) for x,y,t in centers if center-width*.154 <= x < center+width*.165]
    for _, y, label in sorted(region, key=lambda w: w[1]):
        if key(label) != "producto":
            continue
        if not any(key(t)==key(province) and 0 < y-py < 40 for _,py,t in region):
            continue
        columns = [[x for x,py,t in region if abs(py-y)<3 and key(t)==key(month)] for month in months]
        if not all(len(xs)==1 for xs in columns):
            continue
        previous, current = (xs[0] for xs in columns)
        radius = (current-previous)*0.42
        lines = []
        for word in sorted(words, key=lambda w: (w[1]+w[3])/2):
            x, py, t = (word[0]+word[2])/2, (word[1]+word[3])/2, word[4]
            if not center-width*.154 <= x < center+width*.165:
                continue
            if py < y+4:
                continue
            if not lines or py-lines[-1][0] > 3:
                lines.append((py, []))
            lines[-1][1].append((x,t,word[:4]))
        result = []
        for _, cells in lines:
            cells.sort()
            name = " ".join(t for x,t,_ in cells if x < previous-radius)
            if not name:
                continue
            columns = [[(t,box) for x,t,box in cells if abs(x-mid)<radius] for mid in (previous,current)]
            values = [" ".join(t for t,_ in col) for col in columns]
            row = (name if keep_label else key(name.split("(")[0]), values)
            result.append((*row, [[box for _,box in col] for col in columns]) if with_boxes else row)
        return result
    return []


def product_key(label):
    """Separa palabras fusionadas por OCR sin alterar la etiqueta de Bronce."""
    words = key(label).split()
    return " ".join(JOINED_LABELS.get(word, word) for word in words)


class CellReader:
    """Relee un recorte del PDF original a dos escalas para confirmar el decimal."""

    def __init__(self, directory, tessdata, stack, archive_pattern="*.zip"):
        self.directory = directory
        self.tessdata = tessdata
        self.resources = stack.enter_context(ExitStack())
        self.identity = None
        self.glyph_page = None
        self.archive_pattern = archive_pattern
        self.native_digits = None

    def _open_page(self, data, page):
        identity = (data["archive"], data["member"])
        if identity != self.identity:
            self.resources.close()
            with ZipFile(self.directory / identity[0]) as archive:
                content = archive.read(identity[1])
                self.checksum = sha256(content).hexdigest()
                if self.checksum != data["sha256"]:
                    raise ValueError(f"El PDF cambió desde su registro en Bronce: {identity}")
                self.document = self.resources.enter_context(pymupdf.open(stream=content, filetype="pdf"))
            self.identity = identity
            self.glyph_page = None
        return self.document[page-1]

    def verify(self, data, page, words, original, boxes):
        value, evidence = self._initial_read(data, page, words, original, boxes)
        if value == "-" or not boxes:
            return value, evidence
        if PRICE.fullmatch(value) and (not evidence or evidence["metodo"] != "discrepancia_pendiente"):
            return value, evidence
        pdf_page = self._open_page(data, page)
        clip = pymupdf.Rect(boxes[0])
        for box in boxes[1:]:
            clip |= pymupdf.Rect(box)
        clip = (clip + (-3,-1,3,1)) & pdf_page.rect
        if clip.is_empty:
            return value, evidence
        readings = set()
        scales = set()
        thresholds = set()
        segmented = False
        for zoom, threshold in ((4, 90), (6, 160), (6, 90)):
            sample = binarized_cell(pdf_page, clip, zoom, threshold)
            if sample is None:
                continue
            pix, count = sample
            observed = self._read_image(pix).replace(",", ".")
            if PRICE.fullmatch(observed):
                readings.add(observed)
                scales.add(zoom)
                thresholds.add(threshold)
                segmented |= count == len(observed)
        if len(readings) != 1 or not segmented or len(scales) < 2 or len(thresholds) < 2:
            return value, evidence
        reading = readings.pop()
        prior = evidence or {}
        alternatives = {v.replace(",", ".") for v in (original, prior.get("glifos"), prior.get("ocr_recorte"))
                        if v and PRICE.fullmatch(v)}
        if alternatives and reading not in alternatives:
            return value, evidence
        return reading, dict(prior, original=original, ocr_binarizado=reading, metodo="ocr_binarizado_y_segmentacion")

    def _initial_read(self, data, page, words, original, boxes):
        """Conserva el valor leído si las dos lecturas del recorte discrepan."""
        if original == "-" or not boxes:
            return original, None
        pdf_page = self._open_page(data, page)
        if self.glyph_page != page:
            self.glyphs = PageNumberReader(pdf_page, words)
            self.glyph_page = page
        proposal = self.glyphs.read(boxes)
        valid = PRICE.fullmatch(original)
        if valid and proposal == original.replace(",", "."):
            return original, None
        cropped = self.read(data, page, boxes)
        evidence = dict(original=original, glifos=proposal, ocr_recorte=cropped)
        if valid and proposal is None:
            if not cropped or cropped.replace(",", ".") == original.replace(",", "."):
                return original, None
            if self.native_digits is None:
                self.native_digits = native_digit_catalog(self.directory.glob(self.archive_pattern))
            if self.glyphs.corroborate(boxes, cropped.replace(",", "."), (original,),
                                       self.native_digits, self.checksum):
                return cropped, dict(evidence, metodo="ocr_recorte_y_pdf_nativos")
            return original, dict(evidence, metodo="discrepancia_pendiente")
        if proposal and cropped and proposal == cropped.replace(",", "."):
            return cropped, dict(evidence, metodo="glifos_y_ocr_recorte")
        if not valid and proposal and original.isdigit() and proposal.replace(".", "") == original and not cropped:
            return proposal, dict(evidence, metodo="decimal_visible_digitos_conservados")
        if not valid and cropped and not proposal:
            return cropped, dict(evidence, metodo="ocr_celda_dos_escalas")
        if proposal and not (valid and cropped and cropped.replace(",", ".") == original.replace(",", ".")):
            if self.native_digits is None:
                self.native_digits = native_digit_catalog(self.directory.glob(self.archive_pattern))
            if self.glyphs.corroborate(boxes, proposal, (original, cropped), self.native_digits, self.checksum):
                return proposal, dict(evidence, metodo="glifos_locales_y_pdf_nativos")
        if proposal and (valid or cropped):
            return original, dict(evidence, metodo="discrepancia_pendiente")
        return original, None

    def read(self, data, page, boxes):
        if not boxes:
            return None
        pdf_page = self._open_page(data, page)
        clip = pymupdf.Rect(boxes[0])
        for box in boxes[1:]:
            clip |= pymupdf.Rect(box)
        clip = (clip + (-2, -1, 2, 1)) & pdf_page.rect
        if clip.is_empty:
            return None
        readings = []
        for zoom in (4, 6):
            pix = pdf_page.get_pixmap(matrix=pymupdf.Matrix(zoom,zoom), clip=clip)
            reading = self._read_image(pix)
            if not PRICE.fullmatch(reading):
                return None
            readings.append(reading)
        return readings[0] if readings[0] == readings[1] else None

    def _read_image(self, pix):
        width = pix.width * 28 / pix.height
        with pymupdf.open() as sample:
            cell = sample.new_page(width=95+width, height=50)
            cell.insert_text((8,31), "Precio", fontsize=18)
            cell.insert_image(pymupdf.Rect(75,8,75+width,36), pixmap=pix)
            layer = cell.get_textpage_ocr(full=True, language="spa", tessdata=str(self.tessdata), dpi=220)
            return " ".join(w[4] for w in cell.get_text("words", textpage=layer) if w[0]>60)


def display_words(data, field):
    """Sitúa las cajas de Bronce en las coordenadas visibles del PDF."""
    words = data[field]
    crop = pymupdf.Rect(data["cropbox"])
    rotation = data.get("rotation", 0)
    if not rotation:
        return words, crop.width
    matrix = pymupdf.Matrix(rotation)
    bounds = pymupdf.Rect(0, 0, crop.width, crop.height) * matrix
    matrix.e, matrix.f = -bounds.x0, -bounds.y0
    return [[*(pymupdf.Rect(w[:4]) * matrix), *w[4:]] for w in words], bounds.width


def check_month_headers(words, width, month):
    """Corrobora un carácter OCR dudoso en la cabecera con ambos paneles vecinos."""
    verified = [w for w in words if key(w[4]) == month]
    product_headers = [w for w in words if key(w[4]) == "producto"]
    changes = {}
    checked = list(words)
    for index, word in enumerate(words):
        value = key(word[4])
        if len(value) != len(month) or MONTH_COLUMN.fullmatch(value):
            continue
        if sum(a != b for a,b in zip(value,month)) != 1:
            continue
        panel = int(word[0] // (width/3))
        if not any(int(h[0] // (width/3)) == panel and h[0] < word[0] and abs(h[1]-word[1]) < 3
                   for h in product_headers):
            continue
        peers = {int(w[0] // (width/3)) for w in verified if abs(w[1]-word[1]) < 3}
        if peers == set(range(3)) - {panel}:
            checked[index] = [*word[:4], month, *word[5:]]
            changes[panel] = word[4]
    return checked, changes


def positioned_candidates(db, reader=None, *, source_file=None):
    """Devuelve el ordinal de la fila dentro del panel y la lectura de las dos columnas."""
    previous_file = None
    query = """
        SELECT f.file_id, f.sha256, r.page_number, r.payload_json
        FROM raw_files f JOIN raw_records r USING(file_id)
        WHERE f.source='sipa_pdf' AND r.extraction_method='pymupdf_native'
    """
    args = ()
    if source_file is not None:
        query += " AND f.file_id=?"
        args = (source_file,)
    for file_id, checksum, page, payload in db.execute(query + " ORDER BY f.file_id, r.page_number", args):
        data = json.loads(payload)
        data["sha256"] = checksum
        if previous_file != file_id:
            period = None
            previous_file = file_id
        native, width = display_words(data, "words")
        heading = key(" ".join(w[4] for w in native if w[1] < 100).replace("SepƟembre", "Septiembre"))
        match = HEADING.search(heading.replace("segujnda quincena", "segunda quincena"))
        if match:
            period = match.groups()
        elif "quincena" in heading or "boletin de precios mayoristas" in heading:
            period = None
        if period is None:
            continue
        month, year, fortnight = period
        prev = MONTHS[MONTHS.index(month)-1]
        words = display_words(data, "table_words")[0] if "table_words" in data else native
        changes = {}
        if "table_words" in data:
            words, changes = check_month_headers(words, width, month)
        tokens = {key(w[4]) for w in words}
        current_headers = (month + ("q1" if fortnight == "primera" else "q2"), month)
        pairs = [(prev, current) for current in current_headers if current in tokens]
        for token in sorted(tokens):
            printed = MONTH_COLUMN.fullmatch(token)
            if printed:
                earlier = MONTHS[MONTHS.index(printed[1])-1]
                if earlier in tokens and (earlier, token) not in pairs:
                    pairs.append((earlier, token))
        for i, province in enumerate(PROVINCES):
            for earlier, current in pairs:
                rows = panel_rows(words, width, i, province,
                                  (earlier, current), keep_label=True, with_boxes=True)
                if rows:
                    break
            else:
                continue
            for row_number, (label, values, boxes) in enumerate(rows, start=1):
                name, sep, packaging = label.partition("(")
                family = product_key(name).split()[:1]
                if not sep or "%" in packaging or not family or family[0] not in FAMILIES:
                    continue
                if not any(re.search(r"\d", v) or v == "-" for v in values):
                    continue
                original = values.copy()
                evidence = {}
                if reader and data.get("table_word_method") == "native+ocr":
                    for idx, value in enumerate(original):
                        values[idx], check = reader.verify(data, page, words, value, boxes[idx])
                        if check:
                            evidence[("anterior", "actual")[idx]] = check
                valid = all(v == "-" or PRICE.fullmatch(v) for v in values)
                status = "candidato" if valid else "revisar_formato"
                if valid and any(check["metodo"] == "discrepancia_pendiente" for check in evidence.values()):
                    status = "revisar_discrepancia"
                yield row_number, dict(file_id=file_id, archivo=data["member"], pagina=page, provincia=province,
                           anio=int(year), mes=month, quincena=fortnight, familia=family[0],
                           producto=name.strip(), presentacion=packaging.rstrip(")").strip(),
                           columna_anterior=earlier, columna_actual=current, anterior=values[0], actual=values[1],
                           **({"cabecera_ocr_original": changes[i]} if i in changes and current == month else {}),
                           estado_periodo="coincide" if current in current_headers else "revisar_periodo",
                           **({"lectura_original": original, "revision_celdas": evidence}
                              if evidence else {}), estado_lectura=status)


def candidates(db, reader=None):
    for _, payload in positioned_candidates(db, reader):
        yield payload


def store_product_rows(database: Path, file_ids: set[str], directory: Path, pattern: str,
                       tessdata: Path | None) -> Counter:
    """Guarda las filas de precios contra la versión de cada PDF ya registrada en Bronce."""
    totals = Counter()
    with closing(connect(database, timeout=60)) as db, ExitStack() as stack:
        db.execute("PRAGMA foreign_keys=ON")
        reader = CellReader(directory, tessdata, stack, pattern) if tessdata else None
        for file_id in sorted(file_ids):
            records = []
            extracted_at = datetime.now(timezone.utc)
            for row_number, row in positioned_candidates(db, reader, source_file=file_id):
                page = row["pagina"]
                province = row["provincia"]
                records.append(RawRecord(
                    record_id=f"{file_id}:{page}:price:{province}:{row_number}",
                    file_id=file_id, page_number=page, row_number=row_number,
                    payload_json=json.dumps(row, ensure_ascii=False, separators=(",", ":")),
                    extracted_at=extracted_at, extraction_method=PRICE_METHOD,
                    extraction_status=row["estado_lectura"],
                ))
            with db:
                db.execute("BEGIN IMMEDIATE")
                existing = {rid for rid, in db.execute(
                    "SELECT record_id FROM raw_records WHERE file_id=? AND extraction_method=?",
                    (file_id, PRICE_METHOD),
                )}
                inserted = sum(record.record_id not in existing for record in records)
                # Sólo una lectura con verificación de celdas puede revisar una lectura ya guardada.
                changed = insert_raw_records(db, records, refresh=reader is not None)
            totals.update(productos_leidos=len(records), productos_insertados=inserted,
                          productos_actualizados=changed - inserted)
    return totals
