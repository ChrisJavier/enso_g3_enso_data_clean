"""Esquema SQLite de precios de mercados en la capa Domain."""

from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from operator import attrgetter
from pathlib import Path
from sqlite3 import Row, connect

from enso_g3_enso_data_clean.application.use_cases.market_prices import (
    MarketPriceExtraction,
    NUMERIC_FIELDS,
    TEXT_FIELDS,
    normalize_market_prices,
)
from enso_g3_enso_data_clean.domain.market_prices import (
    MarketPrice,
    normalize_decimal,
    normalize_text,
)

PRICE_COLUMNS = (
    "year", "month", "market_type", "market_name", "prefix", "province",
    "canton", "prod_name", "packaging", "quantity", "unit_of_measure",
    "avg_price_usd", "avg_price_usd_per_kg",
)
FORMATTED_FIELDS = (
    *((PRICE_COLUMNS.index(field), normalize_text) for field in TEXT_FIELDS),
    *((PRICE_COLUMNS.index(field), normalize_decimal) for field in NUMERIC_FIELDS),
)


def extract_market_prices(
    database: Path, source_table: str, *, prefix: str
) -> MarketPriceExtraction:
    """Extrae una tabla Tool de precios y normaliza sus filas en memoria."""
    uri = f"{database.resolve().as_uri()}?mode=ro"
    with closing(connect(uri, uri=True)) as connection:
        connection.row_factory = Row
        source = connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?",
            (source_table,),
        ).fetchone()
        if source is None:
            raise ValueError(f"No existe la tabla Tool {source_table}.")
        quoted_table = '"' + source_table.replace('"', '""') + '"'
        rows = connection.execute(
            f"""
            SELECT year, month, market_type, market AS market_name, province, canton,
                   product AS prod_name, packaging, quantity, unit_of_measure,
                   avg_price_usd, avg_price_usd_per_kg
            FROM {quoted_table}
            """
        )
        return normalize_market_prices((dict(row) for row in rows), prefix=prefix)


def create_market_prices_table(database: Path) -> None:
    """Crea la tabla de precios de mercados si aún no existe."""
    with closing(connect(database)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS dom_market_prices (
                id INTEGER PRIMARY KEY,
                year INTEGER,
                month INTEGER,
                market_type TEXT,
                market_name TEXT,
                prefix TEXT,
                province TEXT,
                canton TEXT,
                prod_name TEXT,
                packaging TEXT,
                quantity REAL,
                unit_of_measure TEXT,
                avg_price_usd REAL,
                avg_price_usd_per_kg REAL
            )
            """
        )


def insert_market_prices(
    database: Path, records: Iterable[MarketPrice], *, prefix: str
) -> int:
    """Inserta las ocurrencias nuevas de una fuente en una sola transacción."""
    values_for_record = attrgetter(*PRICE_COLUMNS)
    incoming: Counter[tuple[object, ...]] = Counter()
    for record in records:
        if record.prefix != prefix:
            raise ValueError("Los registros de Domain deben pertenecer a la fuente indicada.")
        incoming[values_for_record(record)] += 1
    if not incoming:
        return 0

    columns = ", ".join(PRICE_COLUMNS)
    placeholders = ", ".join("?" for _ in PRICE_COLUMNS)
    with closing(connect(database)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        stored_rows = connection.execute(
            f"SELECT id, {columns} FROM dom_market_prices WHERE prefix = ?",
            (prefix,),
        )
        existing: Counter[tuple[object, ...]] = Counter()
        updates = []
        for record_id, *stored in stored_rows:
            formatted = stored.copy()
            for index, formatter in FORMATTED_FIELDS:
                formatted[index] = formatter(stored[index])
            existing[tuple(formatted)] += 1
            if formatted != stored:
                updates.append((*formatted, record_id))

        # Aplica el formato vigente a las filas ya cargadas sin cambiar su ID.
        if updates:
            connection.executemany(
                f"UPDATE dom_market_prices SET ({columns}) = ({placeholders}) WHERE id = ?",
                updates,
            )

        new_rows = incoming - existing
        cursor = connection.executemany(
            f"INSERT INTO dom_market_prices ({columns}) VALUES ({placeholders})",
            new_rows.elements(),
        )
        return cursor.rowcount
