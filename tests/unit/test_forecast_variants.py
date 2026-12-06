"""Conexión de las clases de dominio con los dos regresores del contrato."""

import unittest
from dataclasses import replace
from importlib.util import find_spec
from math import isfinite

from enso_g3_enso_data_clean.application.use_cases.modeling.training.tabular_forecast import (
    PriceChangeRegressor, TabularForecaster,
)
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoObservation, ForecastContext, month_end, month_position,
)
from enso_g3_enso_data_clean.infrastructure.modeling.creation.factory import (
    ModelDefinition, create_forecast_models,
)


class PriceChangeTests(unittest.TestCase):
    def test_training_uses_changes_and_prediction_restores_the_price_level(self):
        from unittest.mock import Mock

        estimator = Mock()
        rows = [[1.0, 10.0], [3.0, 8.0]]
        model = PriceChangeRegressor(estimator, origin_column=1, weight=0.5)
        model.fit(rows, [12.0, 7.0])
        estimator.fit.assert_called_once_with(rows, [2.0, -1.0])
        estimator.predict.return_value = [2.0, -1.0]
        self.assertEqual(model.predict(rows), [11.0, 7.5])


@unittest.skipUnless(find_spec("sklearn") and find_spec("xgboost"), "Requiere el extra modeling")
class ForecastVariantsTests(unittest.TestCase):
    def test_real_estimators_use_the_configured_indices_lags_and_cutoff(self):
        indices = ("NIÑO 1+2", "NIÑO 3.4")
        settings = FeatureSettings((0, 1, 2), (3, 6), (1, 2), 24)
        definitions = [ModelDefinition(name, name, 42, 5) for name in ("random_forest", "xgboost")]
        origin = month_position(202410)
        prices = {m: 1 + (m % 11) / 5 for m in range(origin - 47, origin + 1)}
        observations = tuple(
            EnsoObservation(m, float(m % 4), month_end(m), month_end(m + 1), index)
            for m in prices for index in indices
        )
        context = ForecastContext(origin + 1, origin, prices, observations)
        plain = replace(context, enso=())
        for model in create_forecast_models(definitions, settings, ()):
            with self.subTest(model=model.name):
                self.assertIsInstance(model, TabularForecaster)
                self.assertEqual(model.fit(plain).n_features_in_, 7)
                self.assertTrue(isfinite(model.forecast(plain)))

        for model in create_forecast_models(definitions, settings, indices):
            with self.subTest(model=model.name):
                self.assertIsInstance(model, TabularForecaster)
                self.assertEqual(model.fit(context).n_features_in_, 11 if model.include_enso else 7)
                self.assertTrue(isfinite(model.forecast(context)))
                if model.include_enso:
                    self.assertIsNone(model.forecast(plain))
                    for invalid_date in (month_end(origin + 1), month_end(origin - 2)):
                        invalid = tuple(
                            replace(obs, available_on=invalid_date)
                            if obs.index_name == indices[0] and obs.month == origin - 1 else obs
                            for obs in observations
                        )
                        self.assertIsNone(model.forecast(replace(context, enso=invalid)))
