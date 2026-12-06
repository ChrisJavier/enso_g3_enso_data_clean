"""Entrena y consulta el modelo SIPA compartido entre mercados."""

import argparse
import json
import pickle
from configparser import ConfigParser
from functools import partial
from pathlib import Path

from enso_g3_enso_data_clean.application.use_cases.modeling.training.shared_market import (
    fit_and_evaluate, observed_prices,
)
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import MarketSeries, month_position
from enso_g3_enso_data_clean.infrastructure.modeling.artifacts import save_artifact
from enso_g3_enso_data_clean.infrastructure.modeling.creation.regressors import random_forest
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("train", "predict", "report"))
    parser.add_argument("--config", type=Path, default=Path("config/modeling.ini"))
    parser.add_argument("--database", type=Path)
    args = parser.parse_args(argv)
    config = ConfigParser(interpolation=None)
    with args.config.open(encoding="utf-8") as stream:
        config.read_file(stream)
    path = Path(config["pilot"]["artifact_dir"]) / "random_forest" / "mercados_compartidos.pkl"
    if args.action == "train":
        if config.getint("validation", "horizon_months") != 1:
            parser.error("El piloto compartido requiere horizonte mensual de un mes.")
        spec = config["shared"]
        data = SQLiteForecastData(args.database or Path(config["sqlite"]["path"]))
        markets, histories = {}, {}
        for name, value in config["shared_markets"].items():
            canton, market = (part.strip() for part in value.split(",", 1))
            series = MarketSeries(spec["prefix"], spec["market_type"], market, canton,
                                  spec["product"], spec["packaging"], spec.getfloat("quantity"),
                                  spec["unit"])
            markets[name] = series
            histories[name] = observed_prices(data.prices(series))
        f = config["features"]
        settings = FeatureSettings(
            *(tuple(map(int, f[key].split(","))) for key in
              ("price_lags", "moving_windows", "enso_lags")), f.getint("min_training_rows"))
        rf = config["model:random_forest"]
        build = partial(random_forest, rf.getint("seed"), rf.getint("trees"),
                        max_depth=spec.getint("max_depth"),
                        min_samples_leaf=spec.getint("min_samples_leaf"))
        stages = {key: month_position(config.getint("pilot", f"{key}_end"))
                  for key in ("validation", "test")}
        model, report = fit_and_evaluate(markets, histories, settings, build, stages,
                                         config.getint("validation", "test_months"))
        save_artifact(path, (model, report))
    else:
        if not path.is_file():
            parser.error(f"Falta {path}. Ejecuta enso-shared train.")
        with path.open("rb") as stream:
            model, report = pickle.load(stream)
    print(json.dumps(model.predict() if args.action == "predict" else report, indent=2))


if __name__ == "__main__":
    main()
