"""Dimensiones de tiempo, geografía ecuatoriana y ENSO para la capa Oro."""

from calendar import monthrange
from collections.abc import Iterable, Mapping
from contextlib import ExitStack, closing
from pathlib import Path
from sqlite3 import Connection, connect
from .packaging import create_packaging_dimension

from enso_g3_enso_data_clean.medallion.gold.domain.market_price_dimensions import (
    MarketPriceDimensions,
    geography_key,
)
from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import MONTH_NAMES, MarketPrice


def create_domain_dimensions(database: Path) -> None:
    """Crea las dimensiones de referencia y sus claves."""
    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(
            """
            BEGIN;
            CREATE TABLE IF NOT EXISTS dom_dim_time (
                time_id INTEGER PRIMARY KEY,
                year INTEGER NOT NULL CHECK (year BETWEEN 1 AND 9999),
                month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
                month_name TEXT NOT NULL,
                quarter INTEGER NOT NULL CHECK (quarter BETWEEN 1 AND 4),
                month_start TEXT NOT NULL,
                month_end TEXT NOT NULL,
                UNIQUE (year, month),
                CHECK (time_id = year * 100 + month)
            );
            CREATE TABLE IF NOT EXISTS dom_dim_province (
                catalog_year INTEGER NOT NULL,
                province_code TEXT NOT NULL CHECK (province_code GLOB '[0-9][0-9]'),
                province_name TEXT NOT NULL,
                wholesale_market_id INTEGER REFERENCES dom_dim_market(market_id),
                PRIMARY KEY (catalog_year, province_code)
            );
            CREATE TABLE IF NOT EXISTS dom_dim_product (
                product_id INTEGER PRIMARY KEY,
                prod_name TEXT NOT NULL UNIQUE CHECK (length(trim(prod_name)) > 0 AND prod_name=upper(prod_name))
            );
            CREATE TABLE IF NOT EXISTS dom_dim_market (
                market_id INTEGER PRIMARY KEY,
                catalog_year INTEGER,
                province_code TEXT,
                market_name TEXT NOT NULL CHECK (length(trim(market_name)) > 0 AND market_name=upper(market_name)),
                market_acronym TEXT,
                FOREIGN KEY (catalog_year, province_code) REFERENCES dom_dim_province(catalog_year, province_code),
                CHECK ((catalog_year IS NULL) = (province_code IS NULL))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_dom_dim_market_identity
                ON dom_dim_market(coalesce(catalog_year,-1),coalesce(province_code,''),market_name);
            CREATE TABLE IF NOT EXISTS dom_dim_canton (
                catalog_year INTEGER NOT NULL,
                canton_code TEXT NOT NULL
                    CHECK (canton_code GLOB '[0-9][0-9][0-9][0-9]'),
                canton_name TEXT NOT NULL,
                province_code TEXT NOT NULL CHECK (province_code = substr(canton_code, 1, 2)),
                PRIMARY KEY (catalog_year, canton_code),
                FOREIGN KEY (catalog_year, province_code)
                    REFERENCES dom_dim_province(catalog_year, province_code)
            );
            CREATE TABLE IF NOT EXISTS dom_dim_parish (
                catalog_year INTEGER NOT NULL,
                parish_code TEXT NOT NULL
                    CHECK (parish_code GLOB '[0-9][0-9][0-9][0-9][0-9][0-9]'),
                parish_name TEXT NOT NULL,
                canton_code TEXT NOT NULL CHECK (canton_code = substr(parish_code, 1, 4)),
                parish_type TEXT,
                PRIMARY KEY (catalog_year, parish_code),
                FOREIGN KEY (catalog_year, canton_code)
                    REFERENCES dom_dim_canton(catalog_year, canton_code)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_dom_dim_canton_province
                ON dom_dim_canton (catalog_year, province_code, canton_code);
            CREATE TABLE IF NOT EXISTS dom_dim_enso (
                enso_id INTEGER PRIMARY KEY,
                time_id INTEGER NOT NULL REFERENCES dom_dim_time(time_id),
                source TEXT NOT NULL,
                index_name TEXT NOT NULL,
                region TEXT NOT NULL,
                series_version TEXT NOT NULL,
                anomaly_celsius REAL,
                phase TEXT,
                window_start TEXT NOT NULL,
                window_end TEXT NOT NULL,
                available_on TEXT,
                availability_method TEXT,
                UNIQUE (time_id, source, index_name, region, series_version),
                CHECK (window_start <= window_end)
            );
            COMMIT;
            """
        )
        connection.execute("BEGIN IMMEDIATE")
        if "availability_method" not in {r[1] for r in connection.execute("PRAGMA table_info(dom_dim_enso)")}:
            connection.execute("ALTER TABLE dom_dim_enso ADD COLUMN availability_method TEXT")
        create_packaging_dimension(connection)
        cols = {r[1] for r in connection.execute("PRAGMA table_info(dom_dim_province)")}
        if "wholesale_market_id" not in cols:
            connection.execute("ALTER TABLE dom_dim_province ADD COLUMN wholesale_market_id INTEGER REFERENCES dom_dim_market(market_id)")
        if "wholesale_market_name" in cols:
            from .markets import market_resolver
            resolve = market_resolver(connection)
            for year, province, name in connection.execute(
                "SELECT catalog_year,province_code,wholesale_market_name FROM dom_dim_province WHERE wholesale_market_name IS NOT NULL"
            ).fetchall():
                connection.execute("UPDATE dom_dim_province SET wholesale_market_id=? WHERE catalog_year=? AND province_code=?",
                                   (resolve(name, year, province), year, province))
            connection.execute("ALTER TABLE dom_dim_province DROP COLUMN wholesale_market_name")


def populate_province_markets(database: Path) -> None:
    """Selecciona el mayorista con más registros de su tipo por provincia y catálogo."""
    with closing(connect(database)) as connection, connection:
        connection.execute("""
            WITH counts AS (
                SELECT catalog_year, province_code, market_id, COUNT(*) AS observations
                FROM dom_market_prices
                WHERE market_type = 'MAYORISTA' AND province_code IS NOT NULL
                  AND market_id IS NOT NULL
                GROUP BY catalog_year, province_code, market_id
            ), ranked AS (
                SELECT *, rank() OVER (
                    PARTITION BY catalog_year, province_code ORDER BY observations DESC
                ) AS priority FROM counts
            ), selected AS (
                SELECT catalog_year, province_code, min(market_id) AS market
                FROM ranked WHERE priority = 1
                GROUP BY catalog_year, province_code HAVING COUNT(*) = 1
            )
            UPDATE dom_dim_province AS p SET wholesale_market_id = (
                SELECT market FROM selected s WHERE s.catalog_year=p.catalog_year
                AND s.province_code=p.province_code
            )
        """)


def populate_time_dimension(database: Path, forecast_years: int = 20) -> int:
    """Extiende el calendario desde las fechas observadas, sin generar precios."""
    if forecast_years < 0:
        raise ValueError("forecast_years debe ser mayor o igual a cero.")
    with closing(connect(database)) as connection, connection:
        first, last = connection.execute(
            """
            SELECT MIN(year * 12 + month - 1), MAX(year * 12 + month - 1)
            FROM dom_market_prices_detail
            WHERE year BETWEEN 1 AND 9999 AND month BETWEEN 1 AND 12
              AND (avg_price_usd > 0 OR avg_price_usd_per_kg > 0)
            """
        ).fetchone()
        if first is None:
            return 0
        end = min(last + forecast_years * 12, 9999 * 12 + 11)
        return insert_time_months(connection, first, end)


def insert_time_months(connection: Connection, first: int, last: int) -> int:
    """Agrega meses identificados por su posición anual de base cero."""
    periods = []
    for position in range(first, last + 1):
        year, month_index = divmod(position, 12)
        month = month_index + 1
        label = f"{year:04d}-{month:02d}"
        periods.append(
            (
                year * 100 + month,
                year,
                month,
                MONTH_NAMES[month_index].capitalize(),
                month_index // 3 + 1,
                f"{label}-01",
                f"{label}-{monthrange(year, month)[1]:02d}",
            )
        )
    cursor = connection.executemany(
        """
        INSERT INTO dom_dim_time (
            time_id, year, month, month_name, quarter, month_start, month_end
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(time_id) DO NOTHING
        """,
        periods,
    )
    return cursor.rowcount


def read_market_price_dimensions(
    database: Path,
    records: Iterable[MarketPrice],
    *,
    catalog_year: int,
    canton_aliases: Mapping[str, str],
    connection: Connection | None = None,
) -> MarketPriceDimensions:
    """Prepara el calendario y lee las referencias vigentes para la carga de precios."""
    positions = [
        record.year * 12 + record.month - 1
        for record in records
        if record.year is not None and record.month is not None
    ]
    with ExitStack() as stack:
        if connection is None:
            connection = stack.enter_context(closing(connect(database)))
            stack.enter_context(connection)
        provinces = {
            geography_key(name): code
            for code, name in connection.execute(
                "SELECT province_code, province_name FROM dom_dim_province WHERE catalog_year = ?",
                (catalog_year,),
            )
        }
        canton_codes = {
            code: (province, name)
            for code, province, name in connection.execute(
                """
                SELECT canton_code, province_code, canton_name
                FROM dom_dim_canton WHERE catalog_year = ?
                """,
                (catalog_year,),
            )
        }
        if not provinces or not canton_codes:
            raise ValueError(f"Falta cargar el catálogo geográfico INEC {catalog_year}.")

        cantons = {
            (province, geography_key(name)): code
            for code, (province, name) in canton_codes.items()
        }
        for alias, code in canton_aliases.items():
            province, separator, name = alias.partition("|")
            target = canton_codes.get(code)
            if not separator or not name.strip() or target is None or target[0] != province:
                raise ValueError(f"Equivalencia de cantón inválida: {alias} = {code}.")
            cantons[(province, geography_key(name))] = code

        # Una base existente puede tener meses previos guardados aún como año y mes.
        columns = {row[1] for row in connection.execute("PRAGMA table_info(dom_market_prices)")}
        if {"year", "month"} <= columns:
            legacy_bounds = connection.execute(
                """
                SELECT MIN(year * 12 + month - 1), MAX(year * 12 + month - 1)
                FROM dom_market_prices
                WHERE year BETWEEN 1 AND 9999 AND month BETWEEN 1 AND 12
                """
            ).fetchone()
            positions.extend(position for position in legacy_bounds if position is not None)
        if positions:
            insert_time_months(connection, min(positions), max(positions))
        periods = {
            (year, month): time_id
            for year, month, time_id in connection.execute(
                "SELECT year, month, time_id FROM dom_dim_time"
            )
        }
        return MarketPriceDimensions(catalog_year, periods, provinces, cantons)
