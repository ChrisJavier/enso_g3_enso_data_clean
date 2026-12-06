"""Crea o consulta los modelos locales del piloto SIPA."""

import argparse
import json
from configparser import ConfigParser
from dataclasses import asdict
from functools import partial
from pathlib import Path

from enso_g3_enso_data_clean.application.use_cases.modeling.training.pilot import fit_pilot
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import MarketSeries
from enso_g3_enso_data_clean.infrastructure.modeling.creation.regressors import random_forest, xgboost
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData
from enso_g3_enso_data_clean.infrastructure.modeling.artifacts import load_models, save_models


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("train", "predict"))
    parser.add_argument("--config", type=Path, default=Path("config/modeling.ini"))
    parser.add_argument("--series", help="Serie configurada. Por defecto procesa todas.")
    parser.add_argument("--database", type=Path)
    args = parser.parse_args(argv)
    config = ConfigParser(interpolation=None)
    with args.config.open(encoding="utf-8") as stream:
        config.read_file(stream)
    names = [key[7:] for key in config if key.startswith("series:")]
    if not names or args.series and args.series not in names:
        parser.error("Serie desconocida o no configurada.")
    dest = Path(config["pilot"]["artifact_dir"])
    reports = {}
    for name in ([args.series] if args.series else names):
        if args.action == "train":
            s = config[f"series:{name}"]
            series = MarketSeries(s["prefix"], s["market_type"], s["market_name"], s["canton_code"],
                                  s["product"], s["packaging"], s.getfloat("quantity"), s["unit"])
            f = config["features"]
            settings = FeatureSettings(
                *(tuple(map(int, f[key].split(","))) for key in
                  ("price_lags", "moving_windows", "enso_lags")), f.getint("min_training_rows"))
            rf = config["model:random_forest"]
            xgb = config["pilot:xgboost"]
            builders = {
                "random_forest": partial(random_forest, rf.getint("seed"), rf.getint("trees"),
                                         max_depth=s.getint("rf_max_depth"),
                                         min_samples_leaf=s.getint("rf_min_samples_leaf")),
                "xgboost": partial(xgboost, config.getint("model:xgboost", "seed"),
                                   xgb.getint("trees"), max_depth=xgb.getint("max_depth")),
            }
            data = SQLiteForecastData(args.database or Path(config["sqlite"]["path"]))
            fitted = fit_pilot(series, data.prices(series), s["selected_model"], settings, builders)
            save_models(dest, name, fitted)
        else:
            try:
                fitted = load_models(dest, name)
            except FileNotFoundError as error:
                parser.error(f"Falta {error.filename}. Ejecuta primero enso-fit train.")
        reports[name] = fitted.predict()
    print(json.dumps(reports, default=asdict, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
