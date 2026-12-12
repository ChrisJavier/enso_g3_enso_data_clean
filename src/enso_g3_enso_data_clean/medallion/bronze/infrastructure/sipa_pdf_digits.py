"""Contraste de precios rasterizados con caracteres impresos en la misma página."""

from collections import defaultdict
from hashlib import sha256
from math import ceil, floor
import re
from zipfile import ZipFile

import pymupdf


_PRICE = re.compile(r"[0-9]{1,4}[.,][0-9]{2}")


def _runs(flags):
    first = None
    for position, on in enumerate(flags):
        if on and first is None:
            first = position
        elif not on and first is not None:
            yield first, position
            first = None
    if first is not None:
        yield first, position + 1


def binarized_cell(page, clip, zoom, threshold):
    """Aísla el renglón impreso y comprueba dónde está el separador decimal."""
    raw = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, clip=clip)
    ink = []
    for y in range(raw.height):
        row = [v < threshold for v in raw.samples_mv[y*raw.stride:y*raw.stride+raw.width]]
        ink.append(row if sum(row) < .85 * raw.width else [False] * raw.width)
    bands = list(_runs(any(row) for row in ink))
    if not bands:
        return None
    top, bottom = max(bands, key=lambda band: band[1]-band[0])
    ink = ink[top:bottom]
    if len(ink) < 8:
        return None
    columns = list(_runs(any(col) for col in zip(*ink)))
    if len(columns) < 3:
        return None
    separators = []
    for i, (left, right) in enumerate(columns):
        ys = [y for y, row in enumerate(ink) if any(row[left:right])]
        if ys[0] >= len(ink) / 2 and ys[-1]-ys[0]+1 <= .45 * len(ink):
            separators.append(i)
    if separators != [len(columns)-3]:
        return None
    left, right = columns[0][0], columns[-1][1]
    margin = 5
    width, height = right-left+2*margin, len(ink)+2*margin
    pixels = bytearray([255]) * (width*height)
    for y, row in enumerate(ink, start=margin):
        start = y*width+margin
        pixels[start:start+right-left] = bytes(0 if val else 255 for val in row[left:right])
    return pymupdf.Pixmap(pymupdf.csGRAY, width, height, bytes(pixels), False), len(columns)


class PageNumberReader:
    """Busca discrepancias con ejemplos de dígitos de otras celdas de la página.

    La propuesta sirve para elegir qué celdas releer con OCR. Nunca sustituye
    por sí sola el precio del texto original.
    """

    scale = 4

    def __init__(self, page, words):
        self.image = page.get_pixmap(matrix=pymupdf.Matrix(self.scale, self.scale),
                                     colorspace=pymupdf.csGRAY, alpha=False)
        self.pixels = self.image.samples_mv
        self.examples = defaultdict(list)
        for word in words:
            text = word[4]
            if not _PRICE.fullmatch(text):
                continue
            rect = tuple(word[:4])
            shapes = self._shapes(rect)
            if not shapes or len(shapes) != len(text):
                continue
            for char, shape in zip(text, shapes):
                if char.isdigit() and shape is not None:
                    self.examples[char].append((rect, shape))

    def _shapes(self, box):
        # Incluir tinta omitida por el detector al delimitar la palabra OCR.
        scale = self.scale
        x0 = max(0, floor((box[0] - 3) * scale) - self.image.x)
        x1 = min(self.image.width, ceil((box[2] + 3) * scale) - self.image.x)
        y0 = max(0, floor((box[1] - 1) * scale) - self.image.y)
        y1 = min(self.image.height, ceil((box[3] + 1) * scale) - self.image.y)
        if x1 <= x0 or y1 <= y0:
            return None
        width = x1 - x0
        stride = self.image.stride
        gray = []
        for y in range(y0, y1):
            gray.append(self.pixels[stride*y+x0:stride*y+x1])
        # En escaneos de trazo grueso un umbral menor separa dígitos contiguos.
        return self._segment(gray, width, 150) or self._segment(gray, width, 115)

    @staticmethod
    def _segment(gray, width, threshold):
        ink = []
        for pixels in gray:
            row = [v < threshold for v in pixels]
            # Una línea horizontal de la cuadrícula puede atravesar todo el recorte.
            ink.append(row if sum(row) < .85 * width else [False] * width)
        bands = list(_runs(any(row) for row in ink))
        if not bands:
            return None
        top, bottom = max(bands, key=lambda band: band[1]-band[0])
        ink = ink[top:bottom]
        if len(ink) < 8:
            return None
        shapes = []
        for left, right in _runs(any(col) for col in zip(*ink)):
            ys = [i for i, row in enumerate(ink) if any(row[left:right])]
            height = ys[-1] - ys[0] + 1
            if height <= .45 * len(ink) and ys[0] >= len(ink) / 2:
                shapes.append(None)
                continue
            if height < .67 * len(ink) or right-left > height:
                return None
            mask = 0
            for j in range(14):
                line = ink[ys[0]+int((j+.5)*height/14)]
                for i in range(9):
                    mask = (mask << 1) | line[left+int((i+.5)*(right-left)/9)]
            shapes.append(mask)
        if len(shapes) < 4 or shapes.count(None) != 1 or shapes[-3] is not None:
            return None
        return shapes

    def _cell_shapes(self, boxes):
        rect = pymupdf.Rect(boxes[0])
        for box in boxes[1:]:
            rect |= pymupdf.Rect(box)
        return self._shapes(rect)

    @staticmethod
    def _digit(shape, examples, excluded):
        scores = []
        for digit, labeled in examples.items():
            # Los dos vecinos más próximos deben proceder de orígenes distintos.
            by_origin = {}
            for origin, known in labeled:
                if origin not in excluded:
                    distance = (known ^ shape).bit_count()
                    by_origin[origin] = min(distance, by_origin.get(origin, 127))
            best = sorted(by_origin.values())[:2]
            if len(best) == 2:
                scores.append((sum(best), digit))
        scores.sort()
        if len(scores) < 2 or scores[0][0] > 32 or scores[1][0]-scores[0][0] < 8:
            return None
        return scores[0][1]

    def read(self, boxes):
        """Lee los glifos o se abstiene si dos celdas externas no los avalan."""
        shapes = self._cell_shapes(boxes) if boxes else None
        if not shapes:
            return None
        excluded = {tuple(box) for box in boxes}
        digits = []
        for shape in shapes:
            if shape is None:
                digits.append(".")
                continue
            recognized = self._digit(shape, self.examples, excluded)
            if recognized is None:
                return None
            digits.append(recognized)
        return "".join(digits)

    def corroborate(self, boxes, proposal, observations, catalog, source_hash):
        """Contrasta los dígitos en disputa con texto nativo de otros PDF."""
        shapes = self._cell_shapes(boxes)
        if not shapes or len(shapes) != len(proposal):
            return False
        aligned = [s for s in observations if s and _PRICE.fullmatch(s) and len(s) == len(proposal)]
        for index, (shape, char) in enumerate(zip(shapes, proposal)):
            if shape is None:
                if char != ".":
                    return False
            elif not aligned or any(s[index] != char for s in aligned):
                if self._digit(shape, catalog, {source_hash}) != char:
                    return False
        return True


def native_digit_catalog(archives):
    """Extrae formas de dígitos de páginas con precios y texto nativo."""
    examples = defaultdict(list)
    used_hashes = set()
    for archive in sorted(archives):
        collected = 0
        with ZipFile(archive) as bundle:
            for member in sorted(n for n in bundle.namelist() if n.lower().endswith(".pdf")):
                content = bundle.read(member)
                digest = sha256(content).hexdigest()
                if digest in used_hashes:
                    continue
                with pymupdf.open(stream=content, filetype="pdf") as doc:
                    first = doc[0]
                    words = first.get_text("words")
                    if sum(bool(_PRICE.fullmatch(w[4])) for w in words) < 100:
                        continue
                    labeled = PageNumberReader(first, words).examples
                    if len(labeled) != 10:
                        continue
                    for digit, shapes in labeled.items():
                        examples[digit].extend((digest, shape) for _, shape in shapes)
                    collected += 1
                    used_hashes.add(digest)
                    if collected >= 3:
                        break
    return examples
