"""Carga de los renglones de precios del Mercado Mayorista de Quito en Tool."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import connect


def load_quito_tool(database: Path) -> int:
    fields = (
        "original_name", "folder_year", "folder_month", "printed_date", "section",
        "product_group", "product", "variety", "grade", "packaging", "weight_kg",
        "price", "previous_price", "reader", "source_url",
    )
    columns = ", ".join((*fields, "extraction_status"))
    # En los boletines con categoría y tamaño, Bronce llama "group" a la categoría.
    keys = ("group" if field == "product_group" else field for field in fields)
    extracted = ", ".join(f"json_extract(r.payload_json, '$.{key}')" for key in keys)
    incoming = ", ".join(f"excluded.{field}" for field in (*fields, "extraction_status"))
    with closing(connect(database, timeout=60)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS tool_mmdmq_prices (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                original_name TEXT, folder_year TEXT, folder_month TEXT, printed_date TEXT,
                section TEXT, product_group TEXT, product TEXT, variety TEXT, grade TEXT,
                packaging TEXT, weight_kg TEXT, price TEXT, previous_price TEXT,
                reader TEXT, source_url TEXT, extraction_status TEXT NOT NULL
            )
        """)
        changed = db.execute(f"""
            INSERT INTO tool_mmdmq_prices (raw_record_id, {columns})
            SELECT r.record_id, {extracted}, r.extraction_status
            FROM raw_records r JOIN raw_files f USING (file_id)
            WHERE f.source='mmdmq' AND f.file_type='pdf' AND r.extraction_method='mmdmq_price'
            ON CONFLICT(raw_record_id) DO UPDATE SET ({columns}) = ({incoming})
            WHERE ({columns}) IS NOT ({incoming})
        """).rowcount
    logging.getLogger(__name__).info("Tool Quito | filas insertadas o actualizadas: %d", changed)
    return changed
