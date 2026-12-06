"""Entrada de línea de comandos para comparar referencias de pronóstico."""

import argparse
import json
from collections.abc import Sequence
from configparser import ConfigParser, Error
from dataclasses import asdict
from pathlib import Path

from enso_g3_enso_data_clean.application.use_cases.modeling.evaluation.backtest import (
    BacktestSettings,
    backtest,
)
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import EnsoSeries, MarketSeries
from enso_g3_enso_data_clean.infrastructure.modeling.creation.factory import (
    ModelDefinition,
    create_forecast_models,
)
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData


def read_model_definitions(config: ConfigParser, profile: str) -> list[ModelDefinition]:
    names = config.get("profiles", profile).split(",")
    definitions = []
    for name in names:
        name = name.strip()
        section = config[f"model:{name}"]
        definitions.append(
            ModelDefinition(
                name,
                section["algorithm"],
                seed=section.getint("seed", fallback=None),
                trees=section.getint("trees", fallback=None),
            )
        )
    return definitions


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Backtest mensual de precios de mercados.")
    parser.add_argument("--config", type=Path, default=Path("config/modeling.ini"))
    parser.add_argument("--database", type=Path, help="Ruta de una base SQLite local.")
    parser.add_argument("--series", help="Nombre de la serie configurada. Lee todas por defecto.")
    parser.add_argument(
        "--profile",
        choices=("baseline", "without-enso", "paired"),
        default="baseline",
        help="Referencias simples, Random Forest y XGBoost sin ENSO, o comparación pareada.",
    )
    args = parser.parse_args(argv)

    config = ConfigParser(interpolation=None)
    with args.config.open(encoding="utf-8") as stream:
        config.read_file(stream)
    database = args.database or Path(config["sqlite"]["path"])
    validation = config["validation"]
    settings = BacktestSettings(
        validation.getint("horizon_months"),
        validation.getint("test_months"),
        validation.getint("min_history"),
    )
    climate = tuple(
        EnsoSeries(section["source"], section["index_name"], section["region"],
                   section.get("version", "").strip() or None)
        for name in config if name.startswith("enso:")
        for section in (config[name],)
    )
    if args.profile == "paired" and len({series.index_name for series in climate}) < 2:
        parser.error("La comparación pareada requiere los dos índices ENSO configurados.")
    sections = {
        name.removeprefix("series:"): config[name]
        for name in config
        if name.startswith("series:")
    }
    if not sections or (args.series is not None and args.series not in sections):
        parser.error(f"Serie inválida. Series configuradas: {', '.join(sections)}.")

    data = SQLiteForecastData(database)
    try:
        definitions = read_model_definitions(config, args.profile)
        features = None
        if any(item.trainable for item in definitions):
            section = config["features"]
            features = FeatureSettings(
                tuple(map(int, section["price_lags"].split(","))),
                tuple(map(int, section["moving_windows"].split(","))),
                tuple(map(int, section["enso_lags"].split(","))),
                section.getint("min_training_rows"),
            )
        indices = tuple(series.index_name for series in climate) if args.profile == "paired" else ()
        models = create_forecast_models(definitions, features, indices)
    except (Error, KeyError, ValueError) as error:
        parser.error(f"Configuración de modelos inválida: {error}")
    experiments = {}
    for name in ([args.series] if args.series is not None else sections):
        section = sections[name]
        series = MarketSeries(
            section["prefix"], section["market_type"], section["market_name"],
            section["canton_code"], section["product"], section["packaging"],
            section.getfloat("quantity"), section["unit"],
        )
        experiments[name] = {
            "series": asdict(series),
            **backtest(data, series, climate, settings, models),
        }

    report = {
        "database": str(database),
        "target": "avg_price_usd_per_kg",
        "unit": "USD/kg",
        "profile": args.profile,
        "models": [model.name for model in models],
        "model_settings": {
            "definitions": [asdict(item) for item in definitions],
            "features": asdict(features) if features is not None else None,
        },
        "validation": asdict(settings),
        "enso": [asdict(index) for index in climate],
        "experiments": experiments,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, default=asdict))


if __name__ == "__main__":
    main()
