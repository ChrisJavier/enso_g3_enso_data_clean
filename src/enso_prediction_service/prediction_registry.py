"""Versiones mensuales por mercado, algoritmo y variante para la API."""

import argparse
import pickle
from configparser import ConfigParser
from datetime import date
from pathlib import Path
from uuid import uuid4

from enso_g3_enso_data_clean.application.use_cases.modeling.training.shared_market import observed_prices
from enso_g3_enso_data_clean.application.use_cases.modeling.training.tabular_forecast import PredictionModel
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoSeries, ForecastContext, MarketSeries, month_position, time_id,
)
from enso_g3_enso_data_clean.infrastructure.modeling.artifacts import save_artifact
from enso_g3_enso_data_clean.infrastructure.modeling.creation.factory import (
    ModelDefinition, create_forecast_models,
)
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData


class PredictionRegistry:
    def __init__(self, config_path):
        config = ConfigParser(interpolation=None)
        with Path(config_path).open(encoding="utf-8") as stream:
            config.read_file(stream)
        self.config = config
        self.root = Path(config["pilot"]["artifact_dir"]) / "api"
        self.data = SQLiteForecastData(Path(config["sqlite"]["path"]))
        s = config["shared"]
        self.series = {}
        for value in config["shared_markets"].values():
            canton, market = (part.strip() for part in value.split(",", 1))
            series = MarketSeries(s["prefix"], s["market_type"], market, canton, s["product"],
                                  s["packaging"], s.getfloat("quantity"), s["unit"])
            self.series[canton, series.product] = series

    def path(self, series, algorithm, variant, origin):
        return (self.root / algorithm / variant / series.canton_code / series.product
                / f"{time_id(origin)}.pkl")

    def load(self, series, algorithm, variant, origin):
        with self.path(series, algorithm, variant, origin).open("rb") as stream:
            return pickle.load(stream)

    def prepare(self, target):
        config = self.config
        f = config["features"]
        settings = FeatureSettings(*(tuple(map(int, f[k].split(","))) for k in
                                     ("price_lags", "moving_windows", "enso_lags")),
                                   f.getint("min_training_rows"))
        if settings.enso_lags != (1, 2):
            raise ValueError("El contrato requiere rezagos ENSO de uno y dos meses.")
        selectors = [EnsoSeries(s["source"], s["index_name"], s["region"], s["version"] or None)
                     for s in (config["enso:nino12"], config["enso:nino34"])]
        climate = tuple(obs for selector in selectors for obs in self.data.enso(selector))
        definitions = [ModelDefinition(name, name, config.getint(f"model:{name}", "seed"),
                                       config.getint(f"model:{name}", "trees"))
                       for name in ("random_forest", "xgboost")]
        origin = target - 1
        for series in self.series.values():
            rows = [(p, v) for p, v in self.data.prices(series)
                    if month_position(p) <= origin and v is not None and v > 0]
            history = observed_prices(rows) if rows else {}
            context = ForecastContext(target, origin, history, climate)
            for variant, indices in (("without_enso", ()), ("with_enso", tuple(
                    s.index_name for s in selectors))):
                for model in create_forecast_models(definitions, settings, indices):
                    if indices and not model.include_enso:
                        continue
                    algorithm = model.name.removesuffix("_con_enso").removesuffix("_sin_enso")
                    estimator = model.fit(context)
                    if estimator is None:
                        print(series.canton_code, algorithm, variant, "historial insuficiente")
                        continue
                    snapshot = PredictionModel(uuid4().hex, series, algorithm, indices,
                                               ForecastContext(target, origin, history, ()),
                                               settings, estimator)
                    save_artifact(self.path(series, algorithm, variant, origin), snapshot)
                    print(series.canton_code, algorithm, variant, "guardado")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/modeling.ini")
    parser.add_argument("--target-date", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    target = args.target_date
    PredictionRegistry(args.config).prepare(month_position(target.year * 100 + target.month))


if __name__ == "__main__":
    main()
