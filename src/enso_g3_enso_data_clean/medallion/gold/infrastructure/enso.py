"""Carga de la dimensión ENSO desde el histórico RONI de Plata."""

from contextlib import closing
from pathlib import Path
from sqlite3 import connect

from .source_rows import normalized_rows

from enso_g3_enso_data_clean.medallion.gold.domain.enso import classify_enso_phases, normalize_roni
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
