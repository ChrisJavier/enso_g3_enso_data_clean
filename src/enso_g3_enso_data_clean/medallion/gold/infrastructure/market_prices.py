"""Esquema SQLite de precios de mercados en la capa Domain."""

from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from dataclasses import fields, replace
from operator import attrgetter
from pathlib import Path
from sqlite3 import Connection, Row, connect

from enso_g3_enso_data_clean.medallion.gold.application.market_prices import (
    MarketPriceExtraction,
    normalize_market_prices,
)
from enso_g3_enso_data_clean.medallion.gold.domain.market_price_dimensions import (
    MarketPriceDimensions,
    MarketPriceFact,
)
from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import PRODUCT_ALIASES, MarketPrice, normalize_prefix

PRICE_COLUMNS = tuple(field.name for field in fields(MarketPriceFact))
PRICE_VALUES = attrgetter(*PRICE_COLUMNS)
COLUMNS_SQL = ", ".join(PRICE_COLUMNS)
VALUES_SQL = ", ".join("?" for _ in PRICE_COLUMNS)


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
    """Crea el esquema con claves foráneas en una base nueva."""
    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(dom_market_prices)")}
        if not columns or "time_id" in columns:
            connection.execute("BEGIN IMMEDIATE")
            _create_market_prices_schema(connection)


def _create_market_prices_schema(connection: Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dom_market_prices (
            id INTEGER PRIMARY KEY,
            time_id INTEGER REFERENCES dom_dim_time(time_id),
            market_type TEXT,
            market_name TEXT,
            prefix TEXT NOT NULL,
            catalog_year INTEGER,
            province_code TEXT,
            canton_code TEXT,
            prod_name TEXT,
            packaging TEXT,
            quantity REAL,
            unit_of_measure TEXT,
            avg_price_usd REAL,
            avg_price_usd_per_kg REAL,
            FOREIGN KEY (catalog_year, province_code)
                REFERENCES dom_dim_province(catalog_year, province_code),
            FOREIGN KEY (catalog_year, province_code, canton_code)
                REFERENCES dom_dim_canton(catalog_year, province_code, canton_code),
            CHECK ((catalog_year IS NULL) = (province_code IS NULL)),
            CHECK (canton_code IS NULL OR province_code IS NOT NULL)
        )
        """
    )
    connection.execute(
        """
        CREATE VIEW IF NOT EXISTS dom_market_prices_detail AS
        SELECT prices.id, time.year, time.month, prices.market_type, prices.market_name,
               prices.prefix, province.province_name AS province, canton.canton_name AS canton,
               prices.prod_name, prices.packaging, prices.quantity, prices.unit_of_measure,
               prices.avg_price_usd, prices.avg_price_usd_per_kg,
               prices.time_id, prices.catalog_year, prices.province_code, prices.canton_code
        FROM dom_market_prices AS prices
        LEFT JOIN dom_dim_time AS time USING (time_id)
        LEFT JOIN dom_dim_province AS province
             ON province.catalog_year = prices.catalog_year
            AND province.province_code = prices.province_code
        LEFT JOIN dom_dim_canton AS canton
             ON canton.catalog_year = prices.catalog_year
            AND canton.province_code = prices.province_code
            AND canton.canton_code = prices.canton_code
        """
    )


def _migrate_market_prices_schema(
    connection: Connection, dimensions: MarketPriceDimensions
) -> None:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(dom_market_prices)")}
    if not columns.intersection({"year", "source_province", "source_canton"}):
        return
    expected_count = connection.execute("SELECT COUNT(*) FROM dom_market_prices").fetchone()[0]
    connection.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
    connection.execute("ALTER TABLE dom_market_prices RENAME TO dom_market_prices_legacy")
    _create_market_prices_schema(connection)
    if "year" in columns:
        inserted = _copy_legacy_prices(connection, dimensions)
    else:
        inserted = connection.execute(
            f"""
            INSERT INTO dom_market_prices (id, {COLUMNS_SQL})
            SELECT id, {COLUMNS_SQL} FROM dom_market_prices_legacy
            """
        ).rowcount
    if inserted != expected_count:
        raise RuntimeError("La migración no conservó todos los precios de mercados.")
    if connection.execute("PRAGMA foreign_key_check(dom_market_prices)").fetchone():
        raise RuntimeError("La migración produjo referencias inválidas en precios de mercados.")
    connection.execute("DROP TABLE dom_market_prices_legacy")


def _copy_legacy_prices(connection: Connection, dimensions: MarketPriceDimensions) -> int:
    original = connection.execute(
        """
        SELECT id, year, month, market_type, market_name, prefix, province, canton,
               prod_name, packaging, quantity, unit_of_measure, avg_price_usd,
               avg_price_usd_per_kg
        FROM dom_market_prices_legacy
        """
    )
    migrated = []
    for row in original:
        price = MarketPrice(*row)
        price = replace(price, prefix=normalize_prefix(price.prefix))
        fact = dimensions.resolve(price)
        if fact.time_id is None and (price.year is not None or price.month is not None):
            raise ValueError(f"No se pudo migrar el período del precio {price.id}.")
        migrated.append((price.id, *PRICE_VALUES(fact)))
    cursor = connection.executemany(
        f"INSERT INTO dom_market_prices (id, {COLUMNS_SQL}) VALUES (?, {VALUES_SQL})",
        migrated,
    )
    return cursor.rowcount


def insert_market_prices(
    database: Path,
    records: Iterable[MarketPriceFact],
    *,
    prefix: str,
    dimensions: MarketPriceDimensions,
) -> int:
    """Inserta las ocurrencias nuevas de una fuente en una sola transacción."""
    prefix = normalize_prefix(prefix)
    incoming: Counter[tuple[object, ...]] = Counter()
    for record in records:
        if record.prefix != prefix:
            raise ValueError("Los registros de Domain deben pertenecer a la fuente indicada.")
        incoming[PRICE_VALUES(record)] += 1

    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        _migrate_market_prices_schema(connection, dimensions)
        # Conserva los IDs al actualizar nombres de cargas anteriores.
        connection.executemany(
            "UPDATE dom_market_prices SET prod_name = ? WHERE prefix = ? AND prod_name = ?",
            ((canonical, prefix, alias) for alias, canonical in PRODUCT_ALIASES.items()),
        )
        existing = Counter(
            connection.execute(
                f"SELECT {COLUMNS_SQL} FROM dom_market_prices WHERE prefix = ?",
                (prefix,),
            )
        )
        new_rows = incoming - existing
        cursor = connection.executemany(
            f"INSERT INTO dom_market_prices ({COLUMNS_SQL}) VALUES ({VALUES_SQL})",
            new_rows.elements(),
        )
        return cursor.rowcount


def sync_monthly_prices(db, prices, dims, prefix, counts):
    """Sincroniza las series mensuales de una fuente dentro de su transacción."""
    stored = {}
    for row in db.execute(f"SELECT id,{COLUMNS_SQL} FROM dom_market_prices WHERE prefix=?", (prefix,)):
        stored[row[1:-2]] = (row[0], row[-2:])
    for price in prices:
        if price.prefix != prefix:
            raise ValueError("Fuente inesperada en el promedio mensual.")
        fact = dims.resolve(price)
        if (price.province and not fact.province_code) or (price.canton and not fact.canton_code):
            raise ValueError(f"Ubicación INEC sin correspondencia: {price.province}, {price.canton}")
        values = PRICE_VALUES(fact)
        previous = stored.pop(values[:-2], None)
        if previous is None:
            db.execute(f"INSERT INTO dom_market_prices ({COLUMNS_SQL}) VALUES ({VALUES_SQL})", values)
            counts["nuevos"] += 1
        elif previous[1] != values[-2:]:
            db.execute("UPDATE dom_market_prices SET avg_price_usd=?, avg_price_usd_per_kg=? WHERE id=?",
                       (*values[-2:], previous[0]))
            counts["actualizados"] += 1
    db.executemany("DELETE FROM dom_market_prices WHERE id=? AND prefix=?",
                   ((rid, prefix) for rid, _ in stored.values()))
    counts["retirados"] = len(stored)
