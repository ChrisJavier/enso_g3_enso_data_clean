"""Versiones mensuales por mercado, algoritmo y variante para la API."""

import argparse
import hashlib
import os
import pickle
from configparser import ConfigParser
from datetime import date
from functools import lru_cache
from pathlib import Path
from sqlite3 import OperationalError
from urllib.parse import quote
from uuid import uuid4

from enso_g3_enso_data_clean.application.use_cases.modeling.training.shared_market import observed_prices
from enso_g3_enso_data_clean.application.use_cases.modeling.training.tabular_forecast import PredictionModel
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings, forecast_features
from enso_g3_enso_data_clean.domain.forecasting import (
    EnsoSeries, ForecastContext, month_position, time_id,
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
        self.root = (Path(config["pilot"]["artifact_dir"]) / "api").resolve()
        # Windows limita las rutas normales al sumar la huella y el nombre del producto.
        if os.name == "nt" and not str(self.root).startswith("\\\\?\\"):
            absolute = str(self.root)
            if absolute.startswith("\\\\"):
                absolute = "UNC\\" + absolute[2:]
            self.root = Path("\\\\?\\" + absolute)
        self.database = Path(config["sqlite"]["path"]).resolve()
        self.data = SQLiteForecastData(self.database)
        self._catalog = lru_cache(maxsize=4)(lambda version, cutoff: self.data.prediction_series(cutoff))

    @property
    def database_version(self):
        try:
            stat = self.database.stat()
            return self._digest(self.database, stat.st_ino, stat.st_size, stat.st_mtime_ns)
        except OSError as exc:
            raise OperationalError("No se pudo leer la base de predicciones.") from exc

    @staticmethod
    @lru_cache(maxsize=4)
    def _digest(path, inode, size, modified):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def series_at(self, cutoff):
        return self._catalog(self.database_version, cutoff)

    def path(self, series, algorithm, variant, origin, *, version=None):
        product_dir = quote(series.product, safe=" ()-")
        if product_dir.endswith("."):
            product_dir = product_dir.replace(".", "%2E")
        return (self.root / (version or self.database_version) / algorithm / variant / series.canton_code / product_dir
                / f"{time_id(origin)}.pkl")

    def load(self, series, algorithm, variant, origin):
        with self.path(series, algorithm, variant, origin).open("rb") as stream:
            return pickle.load(stream)

    def prepare(self, target):
        version = self.database_version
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
        definitions = [ModelDefinition.from_config(config, name)
                       for name in ("random_forest", "xgboost")]
        origin = target - 1
        ready = []
        for series in self.series_at(time_id(origin)).values():
            rows = [(p, v) for p, v in self.data.prices(series)
                    if month_position(p) <= origin and v is not None and v > 0]
            history = observed_prices(rows) if rows else {}
            context = ForecastContext(target, origin, history, climate)
            if forecast_features(context, origin, target, settings, ()) is None:
                continue
            for variant, indices in (("without_enso", ()), ("with_enso", tuple(
                    s.index_name for s in selectors))):
                for model in create_forecast_models(definitions, settings, indices):
                    if indices and not model.include_enso:
                        continue
                    algorithm = model.name.removesuffix("_con_enso").removesuffix("_sin_enso")
                    estimator = model.fit(context)
                    if estimator is None:
                        print(series.canton_code, series.product, algorithm, variant, "historial insuficiente")
                        continue
                    snapshot = PredictionModel(uuid4().hex, series, algorithm, indices,
                                               ForecastContext(target, origin, history, ()),
                                               settings, estimator)
                    path = self.path(series, algorithm, variant, origin, version=version)
                    if self.database_version != version:
                        raise RuntimeError("La base cambió durante el entrenamiento. Vuelve a prepararlo.")
                    save_artifact(path, snapshot)
                    if algorithm == "random_forest" and variant == "without_enso":
                        ready.append((series.canton_code, series.product))
                    print(series.canton_code, series.product, algorithm, variant, "guardado")
        return ready


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/modeling.ini")
    parser.add_argument("--target-date", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    target = args.target_date
    PredictionRegistry(args.config).prepare(month_position(target.year * 100 + target.month))


if __name__ == "__main__":
    main()
