"""Descarga y extracción de archivos de precios del SIPA."""

import csv
import json
from collections.abc import Collection, Mapping
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
from pathlib import Path
from shutil import copyfileobj
from ssl import CERT_NONE, PROTOCOL_TLS_CLIENT, SSLContext, SSLCertVerificationError
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook

from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile, RawRecord
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import (
    create_bronze_tables,
    insert_raw_file,
)


def open_sipa_workbook(url: str):
    try:
        return urlopen(url, timeout=30)
    except URLError as error:
        if not isinstance(error.reason, SSLCertVerificationError):
            raise
        # El servidor del SIPA puede presentar una cadena incompleta.
        print("No se pudo verificar el certificado del SIPA. Reintentando sin verificarlo.")
        context = SSLContext(PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = CERT_NONE
        return urlopen(url, timeout=30, context=context)


def is_valid_workbook(path: Path) -> bool:
    try:
        with ZipFile(path) as workbook:
            return (
                "xl/workbook.xml" in workbook.namelist()
                and workbook.testzip() is None
            )
    except (FileNotFoundError, BadZipFile):
        return False


def download_sipa_prices(url: str, destination: Path) -> None:
    """Conserva el libro original y solo reemplaza copias inválidas."""
    if is_valid_workbook(destination):
        print(f"El archivo del SIPA ya está disponible en {destination}")
        return

    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        staging = Path(temporary.name)

    try:
        for attempt in range(1, 4):
            try:
                with open_sipa_workbook(url) as response, staging.open("wb") as output:
                    copyfileobj(response, output)
                if not is_valid_workbook(staging):
                    raise BadZipFile("El SIPA no devolvió un archivo XLSX válido.")
            except (URLError, TimeoutError, BadZipFile) as error:
                if attempt == 3:
                    raise RuntimeError(
                        f"No se pudo descargar el Excel del SIPA: {error}"
                    ) from error
            else:
                staging.replace(destination)
                print(f"Archivo del SIPA guardado en {destination}")
                return
    finally:
        staging.unlink(missing_ok=True)


def read_sipa_prices(
    source: Path, *, header_row: int, sheet_names: Collection[str]
) -> RawFile:
    """Lee las hojas de precios del SIPA y conserva los valores originales."""
    raw_file, _ = _read_sipa_workbook(source, header_row, sheet_names)
    return raw_file


def read_sipa_csv(source: Path) -> RawFile:
    """Lee un CSV UTF-8 del SIPA y conserva los valores como texto."""
    content = source.read_bytes()
    checksum = sha256(content).hexdigest()
    file_id = f"sipa:{checksum}"
    extracted_at = datetime.now(timezone.utc)
    records: list[RawRecord] = []
    with StringIO(content.decode("utf-8-sig"), newline="") as stream:
        rows = csv.reader(stream, strict=True)
        headers = next(rows, [])
        if not any(headers):
            raise ValueError(f"El CSV {source} no tiene encabezados en la primera fila.")

        for row_number, values in enumerate(rows, start=2):
            if len(values) != len(headers):
                raise ValueError(
                    f"El registro {row_number} de {source} tiene {len(values)} "
                    f"campos; se esperaban {len(headers)}."
                )
            records.append(
                RawRecord(
                    record_id=f"{file_id}:{row_number}",
                    file_id=file_id,
                    row_number=row_number,
                    payload_json=json.dumps(
                        {"headers": headers, "values": values}, ensure_ascii=False
                    ),
                    extracted_at=extracted_at,
                    extraction_method="csv",
                    extraction_status="extracted",
                )
            )

    return RawFile(
        file_id=file_id,
        source="sipa",
        filename=source.name,
        file_type="csv",
        sha256=checksum,
        received_at=None,
        records=records,
    )


def load_sipa_csv_bronze(source: Path, database: Path) -> int:
    """Lee el CSV, crea las tablas de Bronce y devuelve las filas insertadas."""
    raw_file = read_sipa_csv(source)
    create_bronze_tables(database)
    return insert_raw_file(database, raw_file)


def _read_sipa_workbook(
    source: Path, header_row: int, sheet_names: Collection[str]
) -> tuple[RawFile, dict[str, list[object]]]:
    checksum = sha256(source.read_bytes()).hexdigest()
    file_id = f"sipa:{checksum}"
    extracted_at = datetime.now(timezone.utc)
    records: list[RawRecord] = []
    headers: dict[str, list[object]] = {}
    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        missing = set(sheet_names) - set(workbook.sheetnames)
        if missing:
            names = ", ".join(sorted(missing))
            raise ValueError(f"Faltan hojas esperadas en {source}: {names}")

        for sheet_name in sheet_names:
            rows = workbook[sheet_name].iter_rows(
                min_row=header_row, values_only=True
            )
            header = list(next(rows, ()))
            while header and header[-1] is None:
                header.pop()
            if not header:
                raise ValueError(
                    f"La hoja {sheet_name} no tiene encabezados en la fila {header_row}."
                )

            headers[sheet_name] = header
            for row_number, row in enumerate(rows, start=header_row + 1):
                records.append(
                    RawRecord(
                        record_id=f"{file_id}:{sheet_name}:{row_number}",
                        file_id=file_id,
                        sheet_name=sheet_name,
                        row_number=row_number,
                        payload_json=json.dumps(
                            {"headers": header, "values": row[:len(header)]},
                            ensure_ascii=False,
                            default=str,
                        ),
                        extracted_at=extracted_at,
                        extraction_method="xlsx",
                        extraction_status="extracted",
                    )
                )
        return RawFile(
            file_id=file_id,
            source="sipa",
            filename=source.name,
            file_type="xlsx",
            sha256=checksum,
            received_at=None,
            records=records,
        ), headers
    finally:
        workbook.close()


def extract_sipa_prices(
    source: Path, output_dir: Path, *, header_row: int, price_sheets: Mapping[str, str]
) -> RawFile:
    """Exporta a CSV y devuelve los registros extraídos en la capa Raw."""
    raw_file, headers = _read_sipa_workbook(source, header_row, price_sheets.keys())
    records_by_sheet: dict[str, list[RawRecord]] = {
        sheet_name: [] for sheet_name in price_sheets
    }
    for record in raw_file.records:
        if record.sheet_name is not None:
            records_by_sheet[record.sheet_name].append(record)

    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as staging_dir:
        staging = Path(staging_dir)
        for sheet_name, filename in price_sheets.items():
            with (staging / filename).open("w", encoding="utf-8", newline="") as output:
                writer = csv.writer(output)
                writer.writerow(headers[sheet_name])
                writer.writerows(
                    json.loads(record.payload_json)["values"]
                    for record in records_by_sheet[sheet_name]
                )

        for filename in price_sheets.values():
            destination = output_dir / filename
            (staging / filename).replace(destination)
            print(f"Hoja del SIPA exportada a {destination}")
    return raw_file
