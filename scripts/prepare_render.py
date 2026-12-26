"""Prepara y verifica los recursos de predicción durante el build de Render."""

import argparse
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


def prepare(config_path="config/modeling.ini", *, local=False):
    registry = PredictionRegistry(config_path)
    if not local:
        download_database(os.environ["DATABASE_RELEASE_URL"], registry.database)
    return prepare_models(registry, config_path)


def prepare_models(registry, config_path):
    version = registry.database_version
    print(f"SQLite SHA-256 {version}")
    cutoffs = registry.data.prediction_cutoffs()
    if not cutoffs:
        raise RuntimeError("La base no contiene precios con cantón para entrenar.")
    client = create_app(config_path).test_client()
    catalog = client.get("/api/v1/products")
    if catalog.headers.get("X-Database-SHA256") != version or not catalog.json["products"]:
        raise RuntimeError("El catálogo no corresponde a la base de entrenamiento.")
    for cutoff in cutoffs:
        target = month_position(cutoff) + 1
        target_date = month_end(target).isoformat()
        ready = registry.prepare(target)
        if not ready:
            print(f"Corte {cutoff}: ninguna serie lista para {target_date}.")
            continue
        canton, product = ready[0]
        response = client.get("/api/v1/predictions/without-enso", query_string={
            "target_date": target_date, "province_code": canton[:2],
            "canton_code": canton, "product": product,
        })
        if response.status_code == 200 and response.headers.get("X-Database-SHA256") == version:
            print(f"Corte {cutoff}: {len(ready)} series sin ENSO. Predicción verificada para "
                  f"{target_date}, {canton}, {product}.")
            return response.get_json()
        raise RuntimeError(f"Falló la predicción para {target_date}, {canton}, {product}: "
                           f"HTTP {response.status_code}, {response.get_json()}")
    raise RuntimeError("Ningún corte observado permite generar una predicción con el historial disponible.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help="Usar la SQLite local sin descargar una publicación.")
    prepare(local=parser.parse_args().local)
