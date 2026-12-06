import unittest

from enso_g3_enso_data_clean.application.use_cases.modeling.training.shared_market import fit_and_evaluate
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings


class SharedMarketTests(unittest.TestCase):
    def test_each_cut_excludes_current_and_future_prices_from_all_markets(self):
        fitted_labels = []

        class Regressor:
            def fit(self, features, labels):
                fitted_labels.append(set(labels))

            def predict(self, features):
                return [1.0]

        histories = {name: {m: float(m + offset) for m in range(30)}
                     for name, offset in (("a", 1), ("b", 101))}
        settings = FeatureSettings((0,), (1,), (1,), 2)
        _, report = fit_and_evaluate(dict.fromkeys(histories), histories, settings, Regressor,
                                     {"test": 25}, 1)
        self.assertEqual(fitted_labels[0], set(range(2, 26)) | set(range(102, 126)))
        self.assertEqual(report["test"]["a"]["evaluated"], 1)
        self.assertEqual(report["test"]["b"]["ultimo_precio"]["mae"], 1)
