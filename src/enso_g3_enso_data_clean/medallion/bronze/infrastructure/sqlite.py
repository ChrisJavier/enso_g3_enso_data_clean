"""Persistencia de archivos y registros de Bronce en SQLite."""

from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from sqlite3 import Connection, connect

from enso_g3_enso_data_clean.medallion.bronze.entities import RawFile, RawRecord


def create_bronze_tables(database: Path) -> None:
    """Crea las tablas de Bronce si todavía no existen."""
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(database)) as connection, connection:
        connection.executescript(
            """
            BEGIN;
            CREATE TABLE IF NOT EXISTS raw_files (
                file_id TEXT PRIMARY KEY NOT NULL,
                source TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                received_at TEXT
            );
            CREATE TABLE IF NOT EXISTS raw_records (
                record_id TEXT PRIMARY KEY NOT NULL,
                file_id TEXT NOT NULL REFERENCES raw_files(file_id),
                sheet_name TEXT,
                page_number INTEGER,
                row_number INTEGER,
                payload_json TEXT NOT NULL,
                extracted_at TEXT NOT NULL,
                extraction_method TEXT NOT NULL,
                extraction_status TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_raw_records_file_id
                ON raw_records (file_id);
            COMMIT;
            """
        )


def insert_raw_file(database: Path, raw_file: RawFile) -> int:
    """Inserta el archivo y sus registros juntos. Devuelve las filas nuevas."""
    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(
            """
            INSERT INTO raw_files (
                file_id, source, filename, file_type, sha256, received_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_id) DO NOTHING
            """,
            (
                raw_file.file_id,
                raw_file.source,
                raw_file.filename,
                raw_file.file_type,
                raw_file.sha256,
                raw_file.received_at.isoformat() if raw_file.received_at else None,
            ),
        )
        return insert_raw_records(connection, raw_file.records)


def insert_raw_records(connection: Connection, records: Iterable[RawRecord], *, refresh: bool = False) -> int:
    """Escribe en la transacción del llamador y cuenta las filas nuevas o modificadas."""
    conflict = "DO NOTHING"
    if refresh:
        conflict = """
            DO UPDATE SET payload_json=excluded.payload_json,
                          extraction_status=excluded.extraction_status,
                          extracted_at=excluded.extracted_at
            WHERE raw_records.file_id=excluded.file_id
              AND raw_records.extraction_method=excluded.extraction_method
              AND (raw_records.payload_json<>excluded.payload_json
                   OR raw_records.extraction_status<>excluded.extraction_status)
        """
    rows = (
        (record.record_id, record.file_id, record.sheet_name, record.page_number, record.row_number,
         record.payload_json, record.extracted_at.isoformat(), record.extraction_method, record.extraction_status)
        for record in records
    )
    return connection.executemany(
        """
        INSERT INTO raw_records (
            record_id, file_id, sheet_name, page_number, row_number,
            payload_json, extracted_at, extraction_method, extraction_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(record_id) """ + conflict, rows,
    ).rowcount
