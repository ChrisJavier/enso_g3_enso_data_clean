"""Variables temporales disponibles en el origen de cada pronóstico."""

from dataclasses import dataclass
from math import cos, pi, sin
from statistics import mean

from enso_g3_enso_data_clean.domain.forecasting import ForecastContext, enso_as_of


@dataclass(frozen=True)
class FeatureSettings:
    price_lags: tuple[int, ...]
    moving_windows: tuple[int, ...]
    enso_lags: tuple[int, ...]
    min_training_rows: int

    def __post_init__(self) -> None:
        if (
            not self.price_lags or not self.moving_windows or not self.enso_lags
            or any(lag < 0 for lag in (*self.price_lags, *self.enso_lags))
            or any(window < 1 for window in self.moving_windows)
            or self.min_training_rows < 1
        ):
            raise ValueError("Revisa los rezagos, las ventanas y el mínimo de entrenamiento.")


def forecast_features(
    context: ForecastContext,
    origin: int,
    target: int,
    settings: FeatureSettings,
    climate_indices: tuple[str, ...],
) -> tuple[list[float], list[float]] | None:
    """Construye los mismos predictores de precios para ambas variantes."""
    market = []
    for lag in settings.price_lags:
        price = context.prices.get(origin - lag)
        if price is None:
            return None
        market.append(price)
    for window in settings.moving_windows:
        periods = range(origin - window + 1, origin + 1)
        if any(month not in context.prices for month in periods):
            return None
        market.append(mean(context.prices[month] for month in periods))

    angle = 2 * pi * (target % 12) / 12
    market.extend((sin(angle), cos(angle)))
    climate = []
    if climate_indices:
        available = {
            (observation.index_name, observation.month): observation.anomaly
            for observation in enso_as_of(context.enso, origin)
        }
        for index_name in climate_indices:
            for lag in settings.enso_lags:
                anomaly = available.get((index_name, origin - lag))
                if anomaly is None:
                    return None
                climate.append(anomaly)
    return market, climate
