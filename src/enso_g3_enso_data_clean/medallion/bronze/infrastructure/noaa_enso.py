"""Descarga y lectura de RONI y las regiones Niño de NOAA CPC."""

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile, RawRecord


def download_roni(url: str, destination: Path) -> None:
    download_noaa(url, destination, read_roni)


def download_noaa(url, destination, reader):
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with urlopen(url, timeout=30) as response, staging.open("wb") as output:
            copyfileobj(response, output)
        reader(staging)
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)


def read_roni(path: Path) -> RawFile:
    return _read_table(path, "SEAS YR ANOM".split(), "SEAS YR ANOM".split())


def read_monthly(path: Path) -> RawFile:
    # El encabezado NOAA repite ANOM para cada región.
    return _read_table(path, "YR MON NINO1+2 ANOM NINO3 ANOM NINO4 ANOM NINO3.4 ANOM".split(),
                       "YR MON NINO1+2 ANOM12 NINO3 ANOM3 NINO4 ANOM4 NINO3.4 ANOM34".split())


def _read_table(path, header, fields):
    content = path.read_bytes()
    checksum = sha256(content).hexdigest()
    file_id = f"noaa:{checksum}"
    extracted_at = datetime.now(timezone.utc)
    lines = content.decode("utf-8-sig").splitlines()
    if not lines or lines[0].split() != header:
        raise ValueError(f"Cabecera NOAA inesperada en {path}.")

    records = []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        payload = dict(zip(fields, line.split(), strict=True))
        records.append(
            RawRecord(
                record_id=f"{file_id}:{number}",
                file_id=file_id,
                row_number=number,
                payload_json=json.dumps(payload),
                extracted_at=extracted_at,
                extraction_method="txt",
                extraction_status="extracted",
            )
        )
    if not records:
        raise ValueError(f"El archivo NOAA {path} no contiene observaciones.")
    return RawFile(file_id, "noaa", path.name, "txt", checksum, None, records)
