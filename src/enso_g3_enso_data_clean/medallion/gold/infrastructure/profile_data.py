"""Integra la tabla de precios y sus dimensiones en un DataFrame."""

from contextlib import closing
from pathlib import Path
from sqlite3 import connect

import pandas as pd

from enso_g3_enso_data_clean.domain.forecasting import EnsoSeries


def load_price_dataframe(database: Path, enso: EnsoSeries) -> pd.DataFrame:
    """Lee Oro y conserva exactamente una fila por precio."""
    if not enso.version:
        raise ValueError("Selecciona una versión ENSO para el análisis.")
    uri = f"{database.resolve().as_uri()}?mode=ro"
    with closing(connect(uri, uri=True)) as connection:
        frame = pd.read_sql_query(
            """
            WITH parishes_by_canton AS (
                SELECT catalog_year, canton_code, COUNT(*) AS parish_count,
                       SUM(parish_type = 'URBANA') AS urban_parish_count,
                       SUM(parish_type = 'RURAL') AS rural_parish_count,
                       SUM(parish_type = 'CABECERA CANTONAL') AS canton_seat_count
                FROM dom_dim_parish
                GROUP BY catalog_year, canton_code
            )
            SELECT prices.*, time.month_name, time.quarter, time.month_start, time.month_end,
                   parishes.parish_count, parishes.urban_parish_count,
                   parishes.rural_parish_count, parishes.canton_seat_count,
                   climate.source AS enso_source, climate.index_name AS enso_index,
                   climate.region AS enso_region, climate.series_version AS enso_version,
                   climate.anomaly_celsius AS enso_anomaly_celsius,
                   climate.phase AS enso_phase, climate.window_start AS enso_window_start,
                   climate.window_end AS enso_window_end, climate.available_on AS enso_available_on
            FROM dom_market_prices_detail AS prices
            LEFT JOIN dom_dim_time AS time USING (time_id)
            LEFT JOIN parishes_by_canton AS parishes
                   ON parishes.catalog_year = prices.catalog_year
                  AND parishes.canton_code = prices.canton_code
            LEFT JOIN dom_dim_enso AS climate
                   ON climate.time_id = prices.time_id AND climate.source = ?
                  AND climate.index_name = ? AND climate.region = ?
                  AND climate.series_version = ?
            ORDER BY prices.id
            """,
            connection,
            params=(enso.source, enso.index_name, enso.region, enso.version),
            dtype_backend="numpy_nullable",
        )
    if not frame["id"].is_unique:
        raise ValueError("La unión de dimensiones duplicó filas de precios.")
    return frame
