"""Extrae las páginas de boletines SIPA conservando su ubicación en el ZIP."""

import json
import logging
from concurrent.futures import ProcessPoolExecutor, as_completed
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath
from sqlite3 import connect
from zipfile import ZipFile

import pymupdf

from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile, RawRecord
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_ocr import enrich_pages
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_products import store_product_rows
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import create_bronze_tables, insert_raw_file


def read_bulletin(content, archive, member, checksum, file_id, *, source="sipa_pdf"):
    extracted_at = datetime.now(timezone.utc)
    records = []
    with pymupdf.open(stream=content, filetype="pdf") as document:
        if document.needs_pass or not document.page_count:
            raise ValueError("PDF protegido o sin páginas.")
        for page in document:
            text = page.get_text("text")
            words = page.get_text("words")
            images = [{"bbox": image["bbox"], "width": image["width"], "height": image["height"]}
                      for image in page.get_image_info()]
            payload = {"archive": archive, "member": member, "text": text, "words": words,
                       "images": images, "rotation": page.rotation, "cropbox": tuple(page.cropbox)}
            status = "extracted" if text.strip() else "no_text"
            number = page.number + 1
            records.append(RawRecord(
                record_id=f"{file_id}:{number}", file_id=file_id, page_number=number,
                payload_json=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                extracted_at=extracted_at, extraction_method="pymupdf_native", extraction_status=status,
            ))
    return RawFile(file_id, source, PurePosixPath(member).name, "pdf", checksum, None, records)


def _enrich_member(database, archive, member, checksum, file_id, tessdata):
    with ZipFile(archive) as bundle:
        content = bundle.read(member)
    if sha256(content).hexdigest() != checksum:
        raise ValueError(f"El PDF cambió durante la carga: {archive}/{member}")
    return enrich_pages(database, file_id, content, tessdata)


def extract_bulletins(directory: Path, pattern: str, database: Path, *, tessdata: Path | None = None,
                      workers: int = 1):
    if workers < 1:
        raise ValueError("workers debe ser positivo.")
    if tessdata is not None and not (tessdata / "spa.traineddata").is_file():
        raise FileNotFoundError(f"Falta spa.traineddata en {tessdata}.")
    archives = sorted(directory.glob(pattern))
    if not archives:
        raise FileNotFoundError(f"No se encontraron archivos {pattern} en {directory}.")
    create_bronze_tables(database)
    with closing(connect(database)) as db:
        known = {row[0] for row in db.execute("SELECT file_id FROM raw_files WHERE source='sipa_pdf'")}
    totals = Counter()
    jobs = []
    file_ids = set()
    for archive in archives:
        with ZipFile(archive) as bundle:
            members = [entry for entry in bundle.infolist()
                       if not entry.is_dir() and entry.filename.lower().endswith(".pdf")]
            if not members:
                raise ValueError(f"El archivo {archive} no contiene boletines PDF.")
            for entry in members:
                content = bundle.read(entry)
                checksum = sha256(content).hexdigest()
                # Dos meses pueden tener nombres iguales o el mismo contenido.
                origin = json.dumps([archive.name, entry.filename, checksum]).encode()
                file_id = f"sipa_pdf:{sha256(origin).hexdigest()}"
                file_ids.add(file_id)
                totals["pdf"] += 1
                if file_id in known:
                    totals["ya_cargados"] += 1
                else:
                    try:
                        bulletin = read_bulletin(content, archive.name, entry.filename, checksum, file_id)
                    except (RuntimeError, ValueError) as error:
                        raise ValueError(f"Error al extraer {archive.name}/{entry.filename}: {error}") from error
                    totals["paginas_insertadas"] += insert_raw_file(database, bulletin)
                    totals["paginas_sin_texto"] += sum(r.extraction_status == "no_text" for r in bulletin.records)
                    known.add(file_id)
                if tessdata is not None and workers > 1:
                    jobs.append((database, archive, entry.filename, checksum, file_id, tessdata))
                elif tessdata is not None:
                    totals["paginas_ocr"] += enrich_pages(database, file_id, content, tessdata)
            logging.info("%s | %d boletines PDF", archive.name, len(members))
    if jobs:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            pending = [pool.submit(_enrich_member, *job) for job in jobs]
            for done, future in enumerate(as_completed(pending), start=1):
                totals["paginas_ocr"] += future.result()
                if done % 10 == 0 or done == len(jobs):
                    logging.info("Bronce | PDF procesados: %d/%d", done, len(jobs))
    totals.update(store_product_rows(database, file_ids, directory, pattern, tessdata))
    return totals
