"""Persistencia local del piloto por algoritmo y serie."""

import pickle
from dataclasses import replace
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4


def save_artifact(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            pickle.dump(value, stream)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def save_models(root, series_name, fitted):
    generation = uuid4().hex
    parts = {"ultimo_precio": replace(fitted, regressors={}), **fitted.regressors}
    for algorithm, model in parts.items():
        path = root / algorithm / f"{series_name}.pkl"
        save_artifact(path, (generation, model))


def load_models(root, series_name):
    def read(algorithm):
        with (root / algorithm / f"{series_name}.pkl").open("rb") as stream:
            return pickle.load(stream)

    generation, fitted = read("ultimo_precio")
    for algorithm in ("random_forest", "xgboost"):
        version, estimator = read(algorithm)
        if version != generation:
            raise ValueError(f"Entrenamiento incompleto para {series_name}. Repite enso-fit train.")
        fitted.regressors[algorithm] = estimator
    return fitted
