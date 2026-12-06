"""Prepara y verifica los recursos de predicción durante el build de Render."""

import hashlib
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.domain.forecasting import month_end, month_position
from enso_prediction_service.api import create_app
from enso_prediction_service.prediction_registry import PredictionRegistry


def download_database(base_url, destination):
    url = f"{base_url.rstrip('/')}/{destination.name}"
    curl = ["curl", "--fail", "--silent", "--show-error", "--location", "--retry", "3",
            "--connect-timeout", "20", "--max-time", "240"]
    manifest = subprocess.check_output([*curl, url + ".sha256"], encoding="ascii")
    expected, name = manifest.split()
    if name != destination.name:
        raise ValueError(f"El manifiesto SHA-256 corresponde a {name}.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        staged = Path(staging) / name
        subprocess.run([*curl, "--output", str(staged), url], check=True)
        with staged.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError("El SHA-256 de la base descargada es incorrecto.")
        staged.replace(destination)


def prepare(config_path="config/modeling.ini"):
    registry = PredictionRegistry(config_path)
    download_database(os.environ["DATABASE_RELEASE_URL"], Path(registry.config["sqlite"]["path"]))
    latest = registry.data.latest_price_month()
    if latest is None:
        raise RuntimeError("La base no contiene precios con cantón para entrenar.")
    target = month_position(latest) + 1
    registry.prepare(target)
    target_date = month_end(target).isoformat()
    client = create_app(config_path).test_client()
    for canton, product in registry.series_at(latest):
        response = client.get("/api/v1/predictions/without-enso", query_string={
            "target_date": target_date, "province_code": canton[:2],
            "canton_code": canton, "product": product,
        })
        if response.status_code == 200:
            print(f"Predicción verificada para {target_date}, {canton}, {product}.")
            return
        if response.status_code != 409:
            raise RuntimeError(f"Error durante la predicción de prueba: {response.get_json()}")
    raise RuntimeError(f"Ninguna serie permitió predecir para {target_date}.")


if __name__ == "__main__":
    prepare()
