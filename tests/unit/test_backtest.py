from datetime import date
import unittest

from enso_g3_enso_data_clean.application.use_cases.modeling.evaluation.backtest import (
    BacktestSettings,
    backtest,
)
from enso_g3_enso_data_clean.application.use_cases.modeling.training.tabular_forecast import (
    TabularForecaster,
)
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoObservation,
    EnsoSeries,
    ForecastContext,
    LastObservedPrice,
    MarketSeries,
    month_end,
    month_position,
)


SERIES = MarketSeries("SIPA", "MAYORISTA", "QUITO", "1701", "Papa", "SACO", 100.0, "LIBRA")
ENSO = EnsoSeries("NOAA", "RONI", "NIÑO 3.4", "TEST")


class MemoryData:
    def prices(self, series):
        return [(202401, 10.0), (202402, 12.0), (202404, 20.0)]

    def enso(self, series):
        return [
            EnsoObservation(month_position(202401), -0.6, date(2024, 2, 29), date(2024, 3, 5)),
            EnsoObservation(month_position(202402), -0.9, date(2024, 3, 31), None),
            EnsoObservation(month_position(202403), 0.7, date(2024, 4, 30), date(2024, 3, 20)),
        ]


class TrackContext(LastObservedPrice):
    def __init__(self):
        super().__init__()
        self.contexts = []

    def forecast(self, context):
        self.contexts.append(context)
        return super().forecast(context)


class BacktestTests(unittest.TestCase):
    def test_uses_only_information_available_at_the_origin(self):
        model = TrackContext()
        report = backtest(MemoryData(), SERIES, [ENSO], BacktestSettings(1, 3, 1), [model])

        self.assertEqual(report["skipped"], {"sin_precio_observado": 1})
        self.assertEqual(report["evaluated"], 2)
        self.assertEqual(report["evaluated_with_enso"], 1)
        self.assertEqual(report["metrics"]["ultimo_precio"]["mae"], 5)
        february, april = model.contexts
        self.assertEqual(tuple(february.prices.values()), (10.0,))
        self.assertEqual(february.enso, ())
        self.assertEqual(tuple(april.prices.values()), (10.0, 12.0))
        self.assertEqual([row.anomaly for row in april.enso], [-0.6])

    def test_paired_tabular_models_train_on_the_same_as_of_rows(self):
        class RecordRegressor:
            def fit(self, features, targets):
                self.features = features
                self.targets = targets

            def predict(self, features):
                return [self.targets[-1]]

        january = month_position(202401)
        observations = [
            EnsoObservation(
                month, float(month - january), month_end(month),
                date(2024, 2, 1) if month == january and index == "NIÑO 3.4" else month_end(month),
                index,
            )
            for month in range(january, january + 5)
            for index in ("NIÑO 1+2", "NIÑO 3.4")
        ]
        prices = {month: float(month - january + 1) for month in range(january, january + 6)}
        context = ForecastContext(january + 5, january + 4, prices, tuple(observations))
        settings = FeatureSettings((0,), (1,), (0,), 1)
        plain, climate = RecordRegressor(), RecordRegressor()
        indices = ("NIÑO 1+2", "NIÑO 3.4")

        TabularForecaster("plain", lambda: plain, settings, indices).forecast(context)
        TabularForecaster("climate", lambda: climate, settings, indices, True).forecast(context)

        self.assertEqual(plain.targets, [3.0, 4.0, 5.0])
        self.assertEqual(plain.targets, climate.targets)
        self.assertEqual(plain.features, [row[:-2] for row in climate.features])
        self.assertEqual([row[-2:] for row in climate.features], [[1.0, 1.0], [2.0, 2.0], [3.0, 3.0]])
