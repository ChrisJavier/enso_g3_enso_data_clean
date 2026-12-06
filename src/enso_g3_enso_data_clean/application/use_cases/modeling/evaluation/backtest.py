"""Validación cronológica de pronósticos con los mismos cortes para cada modelo."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import mean
from types import MappingProxyType

from enso_g3_enso_data_clean.application.ports.forecasting import (
    ForecastDataSource,
    ForecastModel,
)
from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoSeries,
    ForecastContext,
    MarketSeries,
    enso_as_of,
    month_position,
    time_id,
)
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings, forecast_features


@dataclass(frozen=True)
class BacktestSettings:
    horizon: int
    test_months: int
    min_history: int

    def __post_init__(self) -> None:
        if min(self.horizon, self.test_months, self.min_history) < 1:
            raise ValueError("El horizonte, los meses de prueba y el historial deben ser positivos.")


@dataclass(frozen=True)
class ForecastResult:
    origin: int
    target: int
    actual: float
    predictions: dict[str, float]
    enso_available: bool
    mase_scale: float | None


def backtest(
    data: ForecastDataSource,
    series: MarketSeries,
    climate: Sequence[EnsoSeries],
    settings: BacktestSettings,
    models: Sequence[ForecastModel],
    *,
    end_period: int | None = None,
    comparable_features: FeatureSettings | None = None,
) -> dict[str, object]:
    if not models or len({model.name for model in models}) != len(models):
        raise ValueError("Se necesitan modelos con nombres distintos.")

    prices: dict[int, float] = {}
    for period, value in data.prices(series):
        if end_period is not None and period > end_period:
            continue
        if value is None or not isfinite(value) or value <= 0:
            continue
        month = month_position(period)
        if month in prices and prices[month] != value:
            raise ValueError(f"Precios incompatibles para {series.market_name} en {period}.")
        prices[month] = value
    if not prices:
        raise ValueError(f"No hay precios utilizables para {series.market_name}.")

    enso = tuple(observation for index in climate for observation in data.enso(index))
    results: list[ForecastResult] = []
    skipped: Counter[str] = Counter()
    unavailable_models: Counter[str] = Counter()
    last_month = month_position(end_period) if end_period is not None else max(prices)
    first_test = last_month - settings.test_months + 1
    if end_period is None:
        first_test = max(min(prices), first_test)
    for target in range(first_test, last_month + 1):
        actual = prices.get(target)
        if actual is None:
            skipped["sin_precio_observado"] += 1
            continue
        origin = target - settings.horizon
        history = {month: price for month, price in prices.items() if month <= origin}
        if len(history) < settings.min_history:
            skipped["historial_insuficiente"] += 1
            continue

        available = enso_as_of(enso, origin)
        context = ForecastContext(target, origin, MappingProxyType(history), available)
        if comparable_features is not None:
            # Mismos cortes que las referencias estacionales y los modelos tabulares.
            if target - 12 not in history or forecast_features(
                context, origin, target, comparable_features, ()
            ) is None:
                skipped["sin_historial_comparable"] += 1
                continue
            usable = sum(
                forecast_features(context, month - settings.horizon, month, comparable_features, ())
                is not None for month in history
            )
            if usable < comparable_features.min_training_rows:
                skipped["entrenamiento_comparable_insuficiente"] += 1
                continue
        predictions = {}
        for model in models:
            prediction = model.forecast(context)
            if prediction is None or not isfinite(prediction):
                skipped["pronostico_no_disponible"] += 1
                unavailable_models[model.name] += 1
                break
            predictions[model.name] = prediction
        else:
            differences = [
                abs(price - history[month - 12])
                for month, price in history.items() if month - 12 in history
            ]
            scale = (mean(differences) or None) if differences else None
            results.append(
                ForecastResult(
                    time_id(origin), time_id(target), actual, predictions, bool(available), scale
                )
            )

    metrics = {}
    if results:
        for model in models:
            errors = [row.predictions[model.name] - row.actual for row in results]
            scaled = [
                abs(error) / row.mase_scale
                for row, error in zip(results, errors, strict=True)
                if row.mase_scale is not None
            ]
            metrics[model.name] = {
                "mae": mean(abs(error) for error in errors),
                "rmse": sqrt(mean(error ** 2 for error in errors)),
                "mase": mean(scaled) if scaled else None,
                "mase_evaluated": len(scaled),
            }

    return {
        "observations": len(prices),
        "test_from": time_id(first_test),
        "test_to": time_id(last_month),
        "evaluated": len(results),
        "skipped": dict(skipped),
        "unavailable_models": dict(unavailable_models),
        "enso_observations": len(enso),
        "enso_with_availability_date": sum(row.available_on is not None for row in enso),
        "enso_coverage": {
            index.index_name: sum(
                row.index_name == index.index_name and row.available_on is not None for row in enso
            )
            for index in climate
        },
        "evaluated_with_enso": sum(row.enso_available for row in results),
        "metrics": metrics,
        "predictions": results,
    }
