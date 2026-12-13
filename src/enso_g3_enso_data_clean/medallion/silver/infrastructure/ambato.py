"""Carga de los renglones de precios del Mercado Mayorista de Ambato en Tool."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import connect


def load_ambato_tool(database: Path) -> int:
    fields = ("register_date", "date_text", "manifest_date", "product", "packaging", "weight_kg", "price", "source_url")
    columns = ", ".join((*fields, "extraction_status"))
    extracted = ", ".join(f"json_extract(r.payload_json, '$.{name}')" for name in fields)
    incoming = ", ".join(f"excluded.{name}" for name in (*fields, "extraction_status"))
    with closing(connect(database, timeout=60)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS tool_mmamb_prices (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                register_date TEXT, date_text TEXT, manifest_date TEXT,
                product TEXT, packaging TEXT, weight_kg TEXT, price TEXT,
                source_url TEXT, extraction_status TEXT NOT NULL
            )
        """)
        changed = db.execute(f"""
            INSERT INTO tool_mmamb_prices (raw_record_id, {columns})
            SELECT r.record_id, {extracted}, r.extraction_status
            FROM raw_records r JOIN raw_files f USING (file_id)
            WHERE f.source='mmamb' AND f.file_type='pdf' AND r.extraction_method='mmamb_price'
            ON CONFLICT(raw_record_id) DO UPDATE SET ({columns}) = ({incoming})
            WHERE ({columns}) IS NOT ({incoming})
        """).rowcount
    logging.getLogger(__name__).info("Tool Ambato | filas insertadas o actualizadas: %d", changed)
    return changed
