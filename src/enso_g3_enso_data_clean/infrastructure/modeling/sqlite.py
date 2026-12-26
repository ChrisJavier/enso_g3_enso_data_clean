"""Lectura de series de la capa Oro sin modificar la base publicada."""

from contextlib import closing
from datetime import date
from pathlib import Path
from sqlite3 import connect

from enso_g3_enso_data_clean.medallion.gold.domain.markets import canonical_market_name
from enso_g3_enso_data_clean.medallion.gold.domain.products import normalize_product
from enso_g3_enso_data_clean.medallion.gold.domain.packaging import normalize_packaging
from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoObservation,
    EnsoSeries,
    MarketSeries,
    month_position,
)


def market_source(connection):
    columns = {r[1] for r in connection.execute("PRAGMA table_info(dom_market_prices)")}
    source = "dom_market_prices"
    if "market_id" in columns:
        source += " LEFT JOIN dom_dim_market USING(market_id)"
    if "product_id" in columns:
        source += " LEFT JOIN dom_dim_product USING(product_id)"
    if "packaging_id" in columns:
        source += " LEFT JOIN dom_dim_packaging USING(packaging_id)"
    return source


class SQLiteForecastData:
    def __init__(self, database: Path) -> None:
        self.uri = f"{database.resolve().as_uri()}?mode=ro"

    def products(self):
        with closing(connect(self.uri, uri=True)) as connection:
            return [row[0] for row in connection.execute(f"""
                SELECT DISTINCT prod_name FROM {market_source(connection)}
                WHERE trim(prod_name) <> '' ORDER BY prod_name
            """)]

    def latest_price_month(self):
        with closing(connect(self.uri, uri=True)) as connection:
            return connection.execute("""
                SELECT MAX(time_id) FROM dom_market_prices
                WHERE avg_price_usd_per_kg > 0 AND canton_code IS NOT NULL
            """).fetchone()[0]

    def prediction_series(self, cutoff):
        with closing(connect(self.uri, uri=True)) as connection:
            rows = connection.execute(f"""
                WITH candidates AS (
                    SELECT prefix, market_type, market_name, canton_code, prod_name,
                           packaging, quantity, unit_of_measure,
                           ROW_NUMBER() OVER (
                               PARTITION BY canton_code, prod_name
                               ORDER BY MAX(time_id) DESC, COUNT(DISTINCT time_id) DESC,
                                        prefix, market_type, market_name, packaging, quantity, unit_of_measure
                           ) AS priority
                    FROM {market_source(connection)}
                    WHERE time_id <= ? AND avg_price_usd_per_kg > 0
                      AND canton_code GLOB '[0-9][0-9][0-9][0-9]' AND trim(prod_name) <> ''
                    GROUP BY prefix, market_type, market_name, canton_code, prod_name,
                             packaging, quantity, unit_of_measure
                )
                SELECT prefix, market_type, market_name, canton_code, prod_name,
                       packaging, quantity, unit_of_measure
                FROM candidates WHERE priority = 1 ORDER BY canton_code, prod_name
            """, (cutoff,))
            return {(row[3], row[4]): MarketSeries(*row) for row in rows}

    def prediction_cutoffs(self):
        with closing(connect(self.uri, uri=True)) as connection:
            return [row[0] for row in connection.execute(f"""
                SELECT DISTINCT time_id FROM {market_source(connection)}
                WHERE time_id IS NOT NULL AND avg_price_usd_per_kg > 0
                  AND canton_code GLOB '[0-9][0-9][0-9][0-9]' AND trim(prod_name) <> ''
                ORDER BY time_id DESC
            """)]

    def prices(self, series: MarketSeries) -> list[tuple[int, float | None]]:
        with closing(connect(self.uri, uri=True)) as connection:
            source = market_source(connection)
            name = series.market_name
            if "dom_dim_market" in source:
                name = canonical_market_name(name)
            product = normalize_product(series.product) if "dom_dim_product" in source else series.product
            package = normalize_packaging(series.packaging) if "dom_dim_packaging" in source else series.packaging
            if package in ("KG", "LIBRA") and "dom_dim_packaging" in source:
                if any(row[1] == "weight_kg" for row in connection.execute("PRAGMA table_info(dom_dim_packaging)")):
                    package = "VENTA POR PESO"
            return connection.execute(
                f"""
                SELECT time_id, avg_price_usd_per_kg
                FROM {source}
                WHERE prefix = ? AND market_type = ? AND market_name = ?
                  AND canton_code = ? AND prod_name = ? AND packaging = ?
                  AND quantity = ? AND unit_of_measure = ?
                  AND time_id IS NOT NULL
                ORDER BY time_id
                """,
                (
                    series.prefix, series.market_type, name,
                    series.canton_code, product, package,
                    series.quantity, series.unit,
                ),
            ).fetchall()

    def enso(self, series: EnsoSeries) -> list[EnsoObservation]:
        with closing(connect(self.uri, uri=True)) as connection:
            rows = connection.execute(
                """
                SELECT time_id, anomaly_celsius, window_end, available_on, series_version
                FROM dom_dim_enso
                WHERE source = ? AND index_name = ? AND region = ?
                  AND (? IS NULL OR series_version = ?)
                  AND anomaly_celsius IS NOT NULL
                ORDER BY time_id
                """,
                (series.source, series.index_name, series.region, series.version, series.version),
            ).fetchall()
            if len({row[4] for row in rows}) > 1:
                raise ValueError(f"Indica una versión para el indicador {series.index_name}.")
            return [
                EnsoObservation(
                    month_position(period),
                    anomaly,
                    date.fromisoformat(window_end),
                    date.fromisoformat(available_on) if available_on is not None else None,
                    series.index_name,
                )
                for period, anomaly, window_end, available_on, _ in rows
            ]
