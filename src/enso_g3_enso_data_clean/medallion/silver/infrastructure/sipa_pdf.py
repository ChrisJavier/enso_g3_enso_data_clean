"""Proyección de las filas quincenales de Bronce a la tabla Tool de boletines SIPA."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import connect


# Columnas de Tool y campos de la lectura original de Bronce.
PRICE_FIELDS = {
    "year": "anio", "month": "mes", "fortnight": "quincena", "province": "provincia",
    "product_family": "familia", "product": "producto", "packaging": "presentacion",
    "previous_column": "columna_anterior", "current_column": "columna_actual",
    "previous_price": "anterior", "current_price": "actual",
    "reading_status": "estado_lectura", "period_status": "estado_periodo",
}


def load_sipa_pdf_tool(database: Path) -> int:
    """Crea la tabla, carga lecturas nuevas y refleja las correcciones de Bronce."""
    columns = ", ".join(PRICE_FIELDS)
    extracted = ", ".join(f"json_extract(r.payload_json, '$.{key}')" for key in PRICE_FIELDS.values())
    incoming = ", ".join(f"excluded.{name}" for name in PRICE_FIELDS)
    with closing(connect(database, timeout=60)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS tool_sipa_pdf_prices (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                year INTEGER, month TEXT, fortnight TEXT, province TEXT,
                product_family TEXT, product TEXT, packaging TEXT,
                previous_column TEXT, current_column TEXT, previous_price TEXT, current_price TEXT,
                reading_status TEXT, period_status TEXT
            )
        """)
        changed = db.execute(f"""
            INSERT INTO tool_sipa_pdf_prices (raw_record_id, {columns})
            SELECT r.record_id, {extracted}
            FROM raw_records AS r JOIN raw_files AS f USING (file_id)
            WHERE f.source='sipa_pdf' AND f.file_type='pdf' AND r.extraction_method='sipa_pdf_price'
            ON CONFLICT(raw_record_id) DO UPDATE SET ({columns}) = ({incoming})
            WHERE ({columns}) IS NOT ({incoming})
        """).rowcount
    logging.getLogger(__name__).info("Tool SIPA PDF | filas insertadas o actualizadas: %d", changed)
    return changed
