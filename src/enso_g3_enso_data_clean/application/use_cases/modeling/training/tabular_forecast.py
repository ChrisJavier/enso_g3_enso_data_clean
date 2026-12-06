"""Entrenamiento de modelos tabulares en cada corte de validación."""

from collections.abc import Callable
from dataclasses import dataclass

from enso_g3_enso_data_clean.application.ports.forecasting import Regressor
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings, forecast_features
from enso_g3_enso_data_clean.domain.forecasting import ForecastContext, MarketSeries


def predictor_row(context, origin, target, settings, indices, include_enso):
    features = forecast_features(context, origin, target, settings, indices)
    if features is None:
        return None
    market, climate = features
    return market + climate if include_enso else market


@dataclass
class PredictionModel:
    version: str
    series: MarketSeries
    algorithm: str
    indices: tuple[str, ...]
    context: ForecastContext
    settings: FeatureSettings
    estimator: Regressor

    def predict(self, context: ForecastContext) -> float | None:
        row = predictor_row(context, context.origin_month, context.target_month,
                            self.settings, self.indices, bool(self.indices))
        return None if row is None else float(self.estimator.predict([row])[0])


@dataclass(frozen=True)
class PriceChangeRegressor:
    """Estima la variación y aplica una corrección parcial al precio de origen."""

    estimator: Regressor
    origin_column: int
    weight: float

    def fit(self, features, targets):
        changes = [target - row[self.origin_column] for row, target in zip(features, targets, strict=True)]
        self.estimator.fit(features, changes)
        return self

    def predict(self, features):
        changes = self.estimator.predict(features)
        return [row[self.origin_column] + self.weight * float(change)
                for row, change in zip(features, changes, strict=True)]


@dataclass(frozen=True)
class TabularForecaster:
    name: str
    build_regressor: Callable[[], Regressor]
    settings: FeatureSettings
    climate_indices: tuple[str, ...] = ()
    include_enso: bool = False
    change_weight: float | None = None

    def forecast(self, context: ForecastContext) -> float | None:
        predictors = self._features(context, context.origin_month, context.target_month)
        if predictors is None:
            return None
        regressor = self.fit(context)
        if regressor is None:
            return None
        return float(regressor.predict([predictors])[0])

    def fit(self, context: ForecastContext) -> Regressor | None:
        """Ajusta el estimador con las etiquetas conocidas hasta el origen."""
        horizon = context.target_month - context.origin_month
        training, labels = [], []
        for target, observed in sorted(context.prices.items()):
            # Cada etiqueta ya se conoce en el corte de evaluación.
            if target > context.origin_month:
                break
            values = self._features(context, target - horizon, target)
            if values is not None:
                training.append(values)
                labels.append(observed)
        if len(training) < self.settings.min_training_rows:
            return None

        regressor = self.build_regressor()
        if self.change_weight is not None:
            regressor = PriceChangeRegressor(regressor, self.settings.price_lags.index(0), self.change_weight)
        regressor.fit(training, labels)
        return regressor

    def _features(
        self, context: ForecastContext, origin: int, target: int
    ) -> list[float] | None:
        return predictor_row(context, origin, target, self.settings,
                             self.climate_indices, self.include_enso)
