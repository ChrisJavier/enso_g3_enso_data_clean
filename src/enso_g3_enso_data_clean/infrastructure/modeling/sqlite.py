"""Lectura de series de la capa Oro sin modificar la base publicada."""

from contextlib import closing
from datetime import date
from pathlib import Path
from sqlite3 import connect

from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoObservation,
    EnsoSeries,
    MarketSeries,
    month_position,
)


class SQLiteForecastData:
    def __init__(self, database: Path) -> None:
        self.uri = f"{database.resolve().as_uri()}?mode=ro"

    def prices(self, series: MarketSeries) -> list[tuple[int, float | None]]:
        with closing(connect(self.uri, uri=True)) as connection:
            return connection.execute(
                """
                SELECT time_id, avg_price_usd_per_kg
                FROM dom_market_prices
                WHERE prefix = ? AND market_type = ? AND market_name = ?
                  AND canton_code = ? AND prod_name = ? AND packaging = ?
                  AND quantity = ? AND unit_of_measure = ?
                  AND time_id IS NOT NULL
                ORDER BY time_id
                """,
                (
                    series.prefix, series.market_type, series.market_name,
                    series.canton_code, series.product, series.packaging,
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
