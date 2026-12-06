"""Dimensiones de tiempo, geografía ecuatoriana y ENSO para la capa Oro."""

from calendar import monthrange
from contextlib import closing
from pathlib import Path
from sqlite3 import connect

from enso_g3_enso_data_clean.domain.market_prices import MONTH_NAMES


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
                PRIMARY KEY (catalog_year, province_code)
            );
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
                UNIQUE (time_id, source, index_name, region, series_version),
                CHECK (window_start <= window_end)
            );
            COMMIT;
            """
        )


def populate_time_dimension(database: Path) -> int:
    """Completa el calendario mensual entre el primer y el último precio."""
    with closing(connect(database)) as connection, connection:
        first, last = connection.execute(
            """
            SELECT MIN(year * 12 + month - 1), MAX(year * 12 + month - 1)
            FROM dom_market_prices
            WHERE year BETWEEN 1 AND 9999 AND month BETWEEN 1 AND 12
            """
        ).fetchone()
        if first is None:
            return 0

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
