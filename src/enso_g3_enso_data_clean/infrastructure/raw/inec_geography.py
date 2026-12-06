"""Lectura del clasificador geográfico oficial del INEC."""

import json
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
from zipfile import ZipFile

from openpyxl import load_workbook

from enso_g3_enso_data_clean.application.raw import RawFile, RawRecord

GEOGRAPHY_SHEETS = ("PROVINCIAS", "CANTONES", "PARROQUIAS")


def download_geography_catalog(url: str, archive: Path, workbook_name: str) -> None:
    if archive.is_file():
        return
    archive.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=archive.parent, delete=False) as output:
        staging = Path(output.name)
    try:
        with urlopen(url, timeout=30) as response, staging.open("wb") as output:
            copyfileobj(response, output)
        with ZipFile(staging) as package:
            package.getinfo(workbook_name)
        staging.replace(archive)
    finally:
        staging.unlink(missing_ok=True)


def read_geography_catalog(archive: Path, workbook_name: str, header_row: int) -> RawFile:
    content = archive.read_bytes()
    checksum = sha256(content).hexdigest()
    file_id = f"inec:{checksum}"
    extracted_at = datetime.now(timezone.utc)
    records = []
    with ZipFile(BytesIO(content)) as package:
        workbook = load_workbook(
            BytesIO(package.read(workbook_name)), read_only=True, data_only=True
        )
        try:
            for sheet_name in GEOGRAPHY_SHEETS:
                rows = workbook[sheet_name].iter_rows(
                    min_row=header_row, values_only=True
                )
                headers = next(rows)
                for row_number, values in enumerate(rows, start=header_row + 1):
                    records.append(
                        RawRecord(
                            record_id=f"{file_id}:{sheet_name}:{row_number}",
                            file_id=file_id,
                            sheet_name=sheet_name,
                            row_number=row_number,
                            payload_json=json.dumps(
                                {"headers": headers, "values": values},
                                ensure_ascii=False,
                                default=str,
                            ),
                            extracted_at=extracted_at,
                            extraction_method="xlsx",
                            extraction_status="extracted",
                        )
                    )
        finally:
            workbook.close()
    return RawFile(file_id, "inec", archive.name, "zip", checksum, None, records)
