"""Publicación tabular de las observaciones RONI en Plata."""

import json
from contextlib import closing
from pathlib import Path
from sqlite3 import connect


def load_roni_tool(database: Path, file_id: str) -> int:
    with closing(connect(database)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute(
            """
            CREATE TABLE IF NOT EXISTS tool_noaa_roni (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                season TEXT NOT NULL,
                year TEXT NOT NULL,
                anomaly TEXT NOT NULL
            )
            """
        )
        rows = db.execute(
            "SELECT record_id, payload_json FROM raw_records WHERE file_id = ?", (file_id,)
        )
        entries = []
        for record_id, payload_json in rows:
            data = json.loads(payload_json)
            entries.append((record_id, data["SEAS"], data["YR"], data["ANOM"]))
        cursor = db.executemany(
            """
            INSERT INTO tool_noaa_roni (raw_record_id, season, year, anomaly)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(raw_record_id) DO NOTHING
            """,
            entries,
        )
        return cursor.rowcount
