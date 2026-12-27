"""Carga de la dimensión ENSO desde los históricos de Plata."""

from contextlib import closing
from pathlib import Path
from sqlite3 import connect

from .source_rows import normalized_rows

from enso_g3_enso_data_clean.medallion.gold.domain.enso import classify_enso_phases, normalize_monthly, normalize_roni
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import insert_time_months


def populate_enso_dimension(
    database: Path,
    file_id: str,
    *,
    source: str,
    index_name: str,
    region: str,
    series_version: str,
    threshold: float,
    min_seasons: int,
) -> int:
    with closing(connect(database)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        rows = db.execute(
            """
            SELECT season, year, anomaly
            FROM tool_noaa_roni
            JOIN raw_records ON raw_records.record_id = tool_noaa_roni.raw_record_id
            WHERE raw_records.file_id = ?
            """,
            (file_id,),
        )
        observations = normalize_roni(normalized_rows(rows))
        if not observations:
            raise ValueError("La fuente RONI no tiene observaciones en Tool.")
        phases = classify_enso_phases(observations, threshold, min_seasons)
        insert_time_months(db, observations[0].month_position, observations[-1].month_position)
        payload = (
            (
                observation.time_id, source, index_name, region, series_version,
                observation.anomaly_celsius, phase, observation.window_start,
                observation.window_end,
            )
            for observation, phase in zip(observations, phases, strict=True)
        )
        cursor = db.executemany(
            """
            INSERT INTO dom_dim_enso (
                time_id, source, index_name, region, series_version, anomaly_celsius,
                phase, window_start, window_end
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(time_id, source, index_name, region, series_version) DO UPDATE SET
                anomaly_celsius = excluded.anomaly_celsius,
                phase = excluded.phase,
                window_start = excluded.window_start,
                window_end = excluded.window_end
            WHERE dom_dim_enso.anomaly_celsius IS NOT excluded.anomaly_celsius
               OR dom_dim_enso.phase IS NOT excluded.phase
               OR dom_dim_enso.window_start IS NOT excluded.window_start
               OR dom_dim_enso.window_end IS NOT excluded.window_end
            """,
            payload,
        )
        return cursor.rowcount


def populate_monthly_enso(database: Path, file_id: str, *, source, series_version, names):
    if len(set(names)) != 2 or len(names) != 2:
        raise ValueError("Se requieren dos índices mensuales distintos.")
    with closing(connect(database)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        rows = db.execute("""
            SELECT year, month, nino12_anomaly, nino34_anomaly
            FROM tool_noaa_sstoi JOIN raw_records ON record_id = raw_record_id
            WHERE file_id = ?
        """, (file_id,))
        months = normalize_monthly(rows)
        insert_time_months(db, min(months), max(months))
        payload = (
            (period, source, name, name, series_version, anomaly, start, end, available)
            for period, start, end, available, anomalies in months.values()
            for name, anomaly in zip(names, anomalies, strict=True)
        )
        return db.executemany("""
            INSERT INTO dom_dim_enso (
                time_id, source, index_name, region, series_version, anomaly_celsius,
                window_start, window_end, available_on, availability_method
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'ESTIMATED_NEXT_MONTH_END')
            ON CONFLICT(time_id, source, index_name, region, series_version) DO UPDATE SET
                anomaly_celsius = excluded.anomaly_celsius,
                window_start = excluded.window_start, window_end = excluded.window_end,
                available_on = excluded.available_on, availability_method = excluded.availability_method
            WHERE dom_dim_enso.anomaly_celsius IS NOT excluded.anomaly_celsius
               OR dom_dim_enso.window_start IS NOT excluded.window_start
               OR dom_dim_enso.window_end IS NOT excluded.window_end
               OR dom_dim_enso.available_on IS NOT excluded.available_on
               OR dom_dim_enso.availability_method IS NOT excluded.availability_method
        """, payload).rowcount
