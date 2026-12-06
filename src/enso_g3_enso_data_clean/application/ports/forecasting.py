"""Contratos de lectura de series y pronóstico."""

from collections.abc import Iterable, Sequence
from typing import Protocol

from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoObservation,
    EnsoSeries,
    ForecastContext,
    MarketSeries,
)


class ForecastDataSource(Protocol):
    def prices(self, series: MarketSeries) -> Iterable[tuple[int, float | None]]: ...

    def enso(self, series: EnsoSeries) -> Iterable[EnsoObservation]: ...


class ForecastModel(Protocol):
    name: str

    def forecast(self, context: ForecastContext) -> float | None: ...


class Regressor(Protocol):
    def fit(self, features: list[list[float]], targets: list[float]) -> object: ...

    def predict(self, features: list[list[float]]) -> Sequence[float]: ...
