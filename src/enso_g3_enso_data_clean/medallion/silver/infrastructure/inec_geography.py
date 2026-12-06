"""Datos tabulares del clasificador geográfico en Plata."""

import json
from contextlib import closing
from pathlib import Path
from sqlite3 import connect

COLUMNS = (
    "DPA_PROVIN", "DPA_DESPRO", "DPA_CANTON", "DPA_DESCAN",
    "DPA_PARROQ", "DPA_DESPAR", "DPA_PARURB", "DPA_DESPARURB",
)


def load_inec_geography_tool(database: Path, file_id: str, catalog_year: int) -> int:
    with closing(connect(database)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_inec_geography (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                catalog_year INTEGER NOT NULL,
                sheet_name TEXT NOT NULL,
                province_code, province_name, canton_code, canton_name,
                parish_code, parish_name, urban_code, urban_name
            )
            """
        )
        rows = db.execute(
            """SELECT record_id, sheet_name, payload_json
               FROM raw_records WHERE file_id = ?""",
            (file_id,),
        )
        values = []
        for record_id, sheet_name, payload_json in rows:
            payload = json.loads(payload_json)
            fields = dict(zip(payload["headers"], payload["values"], strict=True))
            values.append(
                (record_id, catalog_year, sheet_name, *(fields.get(col) for col in COLUMNS))
            )
        cursor = db.executemany(
            """
            INSERT INTO tool_inec_geography VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(raw_record_id) DO NOTHING
            """,
            values,
        )
        return cursor.rowcount
