"""Entrenamiento de modelos tabulares en cada corte de validación."""

from collections.abc import Callable
from dataclasses import dataclass

from enso_g3_enso_data_clean.application.ports.forecasting import Regressor
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings, forecast_features
from enso_g3_enso_data_clean.domain.forecasting import ForecastContext


@dataclass(frozen=True)
class TabularForecaster:
    name: str
    build_regressor: Callable[[], Regressor]
    settings: FeatureSettings
    climate_indices: tuple[str, ...] = ()
    include_enso: bool = False

    def forecast(self, context: ForecastContext) -> float | None:
        predictors = self._features(context, context.origin_month, context.target_month)
        if predictors is None:
            return None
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
        regressor.fit(training, labels)
        return float(regressor.predict([predictors])[0])

    def _features(
        self, context: ForecastContext, origin: int, target: int
    ) -> list[float] | None:
        features = forecast_features(
            context, origin, target, self.settings, self.climate_indices
        )
        if features is None:
            return None
        market, climate = features
        return market + climate if self.include_enso else market
