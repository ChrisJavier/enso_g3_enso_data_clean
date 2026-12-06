"""Datos extraídos de una fuente antes de su transformación."""

from dataclasses import dataclass
from datetime import datetime


@dataclass
class RawRecord:
    """Registro extraído y ubicación dentro de su archivo fuente."""

    record_id: str
    file_id: str
    payload_json: str
    extracted_at: datetime
    extraction_method: str
    extraction_status: str
    sheet_name: str | None = None
    page_number: int | None = None
    row_number: int | None = None


@dataclass
class RawFile:
    """Versión de un archivo fuente y sus registros de Bronce."""

    file_id: str
    source: str
    filename: str
    file_type: str
    sha256: str
    received_at: datetime | None
    records: list[RawRecord]
