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
from enso_g3_enso_data_clean.domain.forecasting import EnsoSeries, MarketSeries, month_position
from enso_g3_enso_data_clean.infrastructure.modeling.creation.factory import (
    ModelDefinition,
    create_forecast_models,
)
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData


def model_definitions(config: ConfigParser, names: Sequence[str]) -> list[ModelDefinition]:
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


def read_model_definitions(config: ConfigParser, profile: str) -> list[ModelDefinition]:
    return model_definitions(config, config.get("profiles", profile).split(","))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Backtest mensual de precios de mercados.")
    parser.add_argument("--config", type=Path, default=Path("config/modeling.ini"))
    parser.add_argument("--database", type=Path, help="Ruta de una base SQLite local.")
    parser.add_argument("--series", help="Nombre de la serie configurada. Lee todas por defecto.")
    parser.add_argument(
        "--profile",
        choices=("baseline", "without-enso", "paired", "pilot"),
        default="baseline",
        help="Referencias, modelos sin ENSO, comparación pareada o selección provisional SIPA.",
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
    names = [args.series] if args.series is not None else list(sections)
    pilot = args.profile == "pilot"
    try:
        if pilot:
            climate = ()
            selected = {name: sections[name]["selected_model"] for name in names}
            definitions = model_definitions(config, list(dict.fromkeys(selected.values())))
            ends = {stage: config.getint("pilot", f"{stage}_end") for stage in ("validation", "test")}
            if any(not 1 <= period % 100 <= 12 for period in ends.values()):
                raise ValueError("Mes del piloto inválido.")
            if month_position(ends["test"]) - month_position(ends["validation"]) < settings.test_months:
                raise ValueError("Los periodos del piloto deben ser cronológicos y disjuntos.")
        else:
            definitions = read_model_definitions(config, args.profile)
        features = None
        if pilot or any(item.trainable for item in definitions):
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
    for name in names:
        section = sections[name]
        series = MarketSeries(
            section["prefix"], section["market_type"], section["market_name"],
            section["canton_code"], section["product"], section["packaging"],
            section.getfloat("quantity"), section["unit"],
        )
        if pilot:
            model = next(model for model in models if model.name == selected[name])
            experiments[name] = {
                "series": asdict(series), "selected_model": model.name,
                "status": config["pilot"]["status"],
                **{stage: backtest(data, series, climate, settings, [model],
                                   end_period=end, comparable_features=features)
                   for stage, end in ends.items()},
            }
        else:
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
