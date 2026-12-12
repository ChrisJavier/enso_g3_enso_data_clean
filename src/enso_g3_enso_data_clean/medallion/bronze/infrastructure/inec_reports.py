"""Extracción de casos SPSS de los reportes de precios del INEC."""

import json
import logging
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import pyreadstat

from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile, RawRecord
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import insert_raw_file


def read_price_reports(archive: Path, source: str):
    with ZipFile(archive) as bundle:
        members = [entry for entry in bundle.infolist()
                   if not entry.is_dir() and entry.filename.lower().endswith(".sav")]
        if not members:
            raise ValueError(f"El archivo {archive} no contiene reportes SPSS.")
        for member in members:
            content = bundle.read(member)
            checksum = sha256(content).hexdigest()
            origin = json.dumps([archive.name, member.filename, checksum]).encode()
            file_id = f"{source}:{sha256(origin).hexdigest()}"
            data, meta = pyreadstat.read_sav(
                BytesIO(content), output_format="dict", user_missing=True,
                apply_value_formats=False, disable_datetime_conversion=True,
            )
            schema = {
                "archive": archive.name, "member": member.filename, "encoding": meta.file_encoding,
                "headers": meta.column_names, "formats": meta.original_variable_types,
                "column_labels": meta.column_labels, "value_labels": meta.variable_value_labels,
                "missing_ranges": meta.missing_ranges,
            }
            extracted_at = datetime.now(timezone.utc)
            columns = [data[name] for name in meta.column_names]
            records = [
                RawRecord(record_id=f"{file_id}:{number}", file_id=file_id, row_number=number,
                          payload_json=json.dumps({**schema, "values": values}, ensure_ascii=False,
                                                  allow_nan=False, separators=(",", ":")),
                          extracted_at=extracted_at, extraction_method="spss_sav", extraction_status="extracted")
                for number, values in enumerate(zip(*columns, strict=True), start=1)
            ]
            if meta.number_rows is not None and len(records) != meta.number_rows:
                raise ValueError(f"Cantidad de casos inconsistente en {archive.name}/{member.filename}")
            yield RawFile(file_id, source, PurePosixPath(member.filename).name, "sav", checksum, None, records)


def load_inec_reports_bronze(database: Path, archive: Path, source: str) -> int:
    total = inserted = 0
    for report in read_price_reports(archive, source):
        added = insert_raw_file(database, report)
        total += len(report.records)
        inserted += added
        logging.getLogger(__name__).info("Bronce %s | %s | casos: %d | nuevos: %d",
                                         source, report.filename, len(report.records), added)
    logging.getLogger(__name__).info("Bronce %s | total: %d | nuevos: %d", source, total, inserted)
    return inserted
