"""Publicación de registros SIPA de Bronce en la capa Tool de SQLite."""

import json
from collections.abc import Iterator, Mapping
from contextlib import closing
from pathlib import Path
from sqlite3 import Cursor, connect

SIPA_HEADERS = (
    "Año", "Mes", "Tipo Mercado", "Mercado", "Provincia", "Cantón",
    "Producto", "Pres.", "Cant.", "Unidad Medida",
    "Promedio de Precio (USD)", "Precio  Promedio (USD/Kg)",
)


def create_sipa_tool_table(database: Path) -> None:
    """Crea la tabla Tool con referencia a cada registro de Bronce."""
    with closing(connect(database)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_sipa_prices (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                year,
                month,
                market_type,
                market,
                province,
                canton,
                product,
                packaging,
                quantity,
                unit_of_measure,
                avg_price_usd,
                avg_price_usd_per_kg
            )
            """
        )


def _read_price_values(records: Cursor) -> Iterator[tuple[object, ...]]:
    for record_id, payload_json in records:
        payload = json.loads(payload_json)
        headers = payload["headers"]
        values = payload["values"]
        if any(headers.count(header) != 1 for header in SIPA_HEADERS):
            raise ValueError(f"Encabezados SIPA incompletos o repetidos en {record_id}.")
        positions = [headers.index(header) for header in SIPA_HEADERS]
        yield (record_id, *(values[index] for index in positions))


def load_sipa_tool(database: Path, price_sheets: Mapping[str, str]) -> int:
    """Carga los registros de mercados de todos los archivos SIPA en Bronce."""
    if not price_sheets:
        raise ValueError("Se necesita al menos una hoja de precios del SIPA.")

    sheet_parameters = ", ".join("?" for _ in price_sheets)
    csv_parameters = ", ".join("?" for _ in price_sheets.values())
    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        records = connection.execute(
            f"""
            SELECT records.record_id, records.payload_json
            FROM raw_records AS records
            JOIN raw_files AS files USING (file_id)
            LEFT JOIN tool_sipa_prices AS tool ON tool.raw_record_id = records.record_id
            WHERE files.source = ?
              AND tool.raw_record_id IS NULL
              AND (
                  (files.file_type = 'xlsx' AND records.sheet_name IN ({sheet_parameters}))
                  OR (files.file_type = 'csv' AND files.filename IN ({csv_parameters}))
              )
            """,
            ("sipa", *price_sheets, *price_sheets.values()),
        )
        inserted = connection.executemany(
            """
            INSERT INTO tool_sipa_prices (
                raw_record_id, year, month, market_type, market, province, canton,
                product, packaging, quantity, unit_of_measure,
                avg_price_usd, avg_price_usd_per_kg
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(raw_record_id) DO NOTHING
            """,
            _read_price_values(records),
        )
        return inserted.rowcount
