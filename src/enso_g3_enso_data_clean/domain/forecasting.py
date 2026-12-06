"""Series mensuales y referencias de pronóstico de precios."""

from calendar import monthrange
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class MarketSeries:
    prefix: str
    market_type: str
    market_name: str
    canton_code: str
    product: str
    packaging: str
    quantity: float
    unit: str


@dataclass(frozen=True)
class EnsoSeries:
    source: str
    index_name: str
    region: str
    version: str | None


@dataclass(frozen=True)
class EnsoObservation:
    """Observación cuyo mes usa la misma posición que los cortes del pronóstico."""

    month: int
    anomaly: float
    window_end: date
    available_on: date | None
    index_name: str = ""


@dataclass(frozen=True)
class ForecastContext:
    """Información de un corte. Los meses se expresan como posiciones consecutivas."""

    target_month: int
    origin_month: int
    prices: Mapping[int, float]
    enso: tuple[EnsoObservation, ...]


def month_position(time_id: int) -> int:
    year, month = divmod(time_id, 100)
    return year * 12 + month - 1


def time_id(position: int) -> int:
    year, month_index = divmod(position, 12)
    return year * 100 + month_index + 1


def month_end(position: int) -> date:
    year, month_index = divmod(position, 12)
    month = month_index + 1
    return date(year, month, monthrange(year, month)[1])


def enso_as_of(
    observations: Iterable[EnsoObservation], origin: int
) -> tuple[EnsoObservation, ...]:
    cutoff = month_end(origin)
    return tuple(
        observation
        for observation in observations
        if observation.available_on is not None
        and observation.available_on <= cutoff
        and observation.window_end <= cutoff
        and observation.month <= origin
    )


class LastObservedPrice:
    def __init__(self, name: str = "ultimo_precio") -> None:
        self.name = name

    def forecast(self, context: ForecastContext) -> float | None:
        return context.prices[max(context.prices)] if context.prices else None


class SeasonalNaive:
    def __init__(self, name: str = "mismo_mes_ano_anterior") -> None:
        self.name = name

    def forecast(self, context: ForecastContext) -> float | None:
        return context.prices.get(context.target_month - 12)
