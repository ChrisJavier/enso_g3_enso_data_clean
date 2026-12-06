"""Descarga y lectura del histórico oficial de RONI."""

import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile, RawRecord


def download_roni(url: str, destination: Path) -> None:
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with urlopen(url, timeout=30) as response, staging.open("wb") as output:
            copyfileobj(response, output)
        read_roni(staging)
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)


def read_roni(path: Path) -> RawFile:
    content = path.read_bytes()
    checksum = sha256(content).hexdigest()
    file_id = f"noaa:{checksum}"
    extracted_at = datetime.now(timezone.utc)
    lines = content.decode("utf-8-sig").splitlines()
    if not lines or lines[0].split() != ["SEAS", "YR", "ANOM"]:
        raise ValueError(f"Cabecera RONI inesperada en {path}.")

    records = []
    for number, line in enumerate(lines[1:], start=2):
        if not line.strip():
            continue
        season, year, anomaly = line.split()
        records.append(
            RawRecord(
                record_id=f"{file_id}:{number}",
                file_id=file_id,
                row_number=number,
                payload_json=json.dumps({"SEAS": season, "YR": year, "ANOM": anomaly}),
                extracted_at=extracted_at,
                extraction_method="txt",
                extraction_status="extracted",
            )
        )
    if not records:
        raise ValueError(f"El archivo RONI {path} no contiene observaciones.")
    return RawFile(file_id, "noaa", path.name, "txt", checksum, None, records)
