"""Proyección de los tres diseños SPSS de precios del INEC en una tabla Tool."""

import json
import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import connect


FIELDS = {
    "Producto": "product", "UnidadMedida": "unit_of_measure", "mercado": "market",
    "Mercado": "market", "categoria": "category", "CategoríaProducto": "category",
    "FechaInvestigación": "survey_date_spss", "FechaInv": "survey_date_text",
    "FechaRegistro": "registration_date", "TipoMercado": "market_type", "Provincia": "province",
    "Cantón": "canton", "PrecioPresentaciónUSD": "price_per_presentation_usd",
    "Presentación": "numeric_presentation", "Pres": "packaging", "Cant": "quantity",
    "Peso": "weight", "Equivalencia": "equivalence", "PrecioUSDUnidad": "price_per_unit_usd",
    "PrecioUSD": "price_usd", "PrecioUSDKg": "price_usd_per_kg", "Investigador": "investigator",
    "Noticia": "news", "Justificación": "justification", "TipodeObservación": "observation_type",
}


def load_inec_reports_tool(database: Path, source: str) -> int:
    columns = ("report_filename", *dict.fromkeys(FIELDS.values()))
    names = ", ".join(columns)
    incoming = ", ".join(f"excluded.{name}" for name in columns)
    with closing(connect(database, timeout=60)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS tool_inec_prices (
                raw_record_id TEXT PRIMARY KEY NOT NULL REFERENCES raw_records(record_id),
                report_filename TEXT NOT NULL, product TEXT, unit_of_measure TEXT, market TEXT,
                category TEXT, survey_date_spss REAL, survey_date_text TEXT, registration_date TEXT,
                market_type TEXT, province TEXT, canton TEXT, price_per_presentation_usd REAL,
                numeric_presentation REAL, packaging TEXT, quantity REAL, weight REAL, equivalence TEXT,
                price_per_unit_usd REAL, price_usd REAL, price_usd_per_kg REAL,
                investigator TEXT, news TEXT, justification TEXT, observation_type TEXT
            )
        """)
        records = db.execute("""
            SELECT r.record_id, f.filename, r.payload_json
            FROM raw_records r JOIN raw_files f USING (file_id)
            WHERE f.source=? AND f.file_type='sav' AND r.extraction_method='spss_sav'
        """, (source,))
        changed = db.executemany(f"""
            INSERT INTO tool_inec_prices (raw_record_id, {names})
            VALUES ({", ".join("?" for _ in range(1 + len(columns)))})
            ON CONFLICT(raw_record_id) DO UPDATE SET ({names}) = ({incoming})
            WHERE ({names}) IS NOT ({incoming})
        """, _project(records, columns)).rowcount
    logging.getLogger(__name__).info("Tool %s | filas insertadas o actualizadas: %d", source, changed)
    return changed


def _project(records, columns):
    for record_id, filename, payload in records:
        row = json.loads(payload)
        projected = {"report_filename": filename}
        for field, value in zip(row["headers"], row["values"], strict=True):
            column = FIELDS.get(field)
            if column is None or column in projected:
                raise ValueError(f"Campo SPSS inesperado o repetido en {record_id}: {field}")
            projected[column] = value
        yield (record_id, *(projected.get(column) for column in columns))
