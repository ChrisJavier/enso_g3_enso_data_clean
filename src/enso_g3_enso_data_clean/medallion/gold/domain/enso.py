"""Normalización de temporadas RONI y anomalías mensuales del Pacífico."""

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import groupby, pairwise

from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import (
    normalize_decimal,
    normalize_month,
    normalize_text,
    normalize_year,
)

SEASONS = ("DJF", "JFM", "FMA", "MAM", "AMJ", "MJJ",
           "JJA", "JAS", "ASO", "SON", "OND", "NDJ")


@dataclass(frozen=True)
class EnsoObservation:
    month_position: int
    anomaly_celsius: float
    window_start: str
    window_end: str

    @property
    def time_id(self) -> int:
        year, month_index = divmod(self.month_position, 12)
        return year * 100 + month_index + 1


def normalize_monthly(rows):
    """Usa solo anomalías mensuales. Las temperaturas absolutas permanecen en Bronce."""
    months = {}
    for raw_year, raw_month, raw12, raw34 in rows:
        year, month = normalize_year(raw_year), normalize_month(raw_month)
        anomalies = normalize_decimal(raw12), normalize_decimal(raw34)
        if not year or not month or any(a is None or abs(a) >= 90 for a in anomalies):
            raise ValueError(f"Mes o anomalía NOAA inválida en {raw_year}-{raw_month}.")
        position = year * 12 + month - 1
        if position in months:
            raise ValueError(f"Mes NOAA duplicado en {year}-{month}.")
        next_year, next_index = divmod(position + 1, 12)
        # CPC actualiza aproximadamente el día 10. Se estima el cierre del mes siguiente.
        available = f"{next_year:04d}-{next_index + 1:02d}-{monthrange(next_year, next_index + 1)[1]}"
        months[position] = (year * 100 + month, f"{year:04d}-{month:02d}-01",
                            f"{year:04d}-{month:02d}-{monthrange(year, month)[1]}", available, anomalies)
    if not months or len(months) != max(months) - min(months) + 1:
        raise ValueError("La serie mensual NOAA está vacía o contiene discontinuidades.")
    return months


def normalize_roni(rows: Iterable[tuple[str, str, str]]) -> list[EnsoObservation]:
    positions = {season: index for index, season in enumerate(SEASONS)}
    observations = []
    for season, raw_year, raw_anomaly in rows:
        season = normalize_text(season, uppercase=True)
        year = normalize_year(raw_year)
        anomaly = normalize_decimal(raw_anomaly)
        if year is None or anomaly is None or season not in positions:
            raise ValueError(f"Observación RONI inválida: {season} {raw_year} {raw_anomaly}.")

        center = year * 12 + positions[season]
        start_year, start_index = divmod(center - 1, 12)
        end_year, end_index = divmod(center + 1, 12)
        end_month = end_index + 1
        observations.append(
            EnsoObservation(
                month_position=center,
                anomaly_celsius=anomaly,
                window_start=f"{start_year:04d}-{start_index + 1:02d}-01",
                window_end=f"{end_year:04d}-{end_month:02d}-{monthrange(end_year, end_month)[1]:02d}",
            )
        )
    observations.sort(key=lambda observation: observation.month_position)
    if any(b.month_position != a.month_position + 1 for a, b in pairwise(observations)):
        raise ValueError("La serie RONI tiene meses duplicados o discontinuos.")
    return observations


def classify_enso_phases(
    observations: list[EnsoObservation], threshold: float, min_seasons: int
) -> list[str | None]:
    if threshold <= 0 or min_seasons < 1:
        raise ValueError("La clasificación ENSO requiere un umbral y una duración positivos.")

    def band(observation: EnsoObservation) -> str:
        if observation.anomaly_celsius > threshold:
            return "EL NIÑO"
        if observation.anomaly_celsius < -threshold:
            return "LA NIÑA"
        return "NEUTRO"

    phases: list[str | None] = []
    for phase, run in groupby(observations, key=band):
        count = sum(1 for _ in run)
        if phase == "NEUTRO" or count >= min_seasons:
            phases.extend([phase] * count)
        else:
            # Una racha abierta aún puede alcanzar la duración mínima.
            at_end = len(phases) + count == len(observations)
            phases.extend([None if at_end else "NEUTRO"] * count)
    return phases
