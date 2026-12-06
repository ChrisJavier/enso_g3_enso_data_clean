"""Comparación mensual de los pronósticos por cantón y producto."""

import argparse
import csv
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from configparser import ConfigParser
from pathlib import Path
from statistics import mean

from enso_g3_enso_data_clean.application.use_cases.modeling.training.shared_market import observed_prices
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import ForecastContext, month_position, time_id
from enso_g3_enso_data_clean.infrastructure.modeling.creation.factory import ModelDefinition, create_forecast_models
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData


METHODS = ("ultimo_precio", "random_forest", "xgboost")


def evaluate(task):
    series, targets, database, settings, definitions = task
    prices = observed_prices(SQLiteForecastData(database).prices(series))
    models = create_forecast_models(definitions, settings, ())
    rows = []
    for target in targets:
        origin = target - 1
        if target not in prices or origin not in prices:
            continue
        history = {month: value for month, value in prices.items() if month <= origin}
        context = ForecastContext(target, origin, history, ())
        forecasts = [model.forecast(context) for model in models]
        if None in forecasts:
            continue
        rows.append(dict(producto=series.product, canton=series.canton_code,
                         mercado=series.market_name, presentacion=series.packaging,
                         cantidad=series.quantity, unidad=series.unit, origen=time_id(origin),
                         mes=time_id(target), observado=prices[target], ultimo_precio=prices[origin],
                         **{name: round(value, 3) for name, value in zip(METHODS[1:], forecasts, strict=True)}))
    return rows


def metrics(rows, stage, result):
    result[f"meses_{stage}"] = len(rows)
    errors = {m: [abs(row[m] - row["observado"]) for row in rows] for m in METHODS}
    for m in METHODS:
        result[f"mae_{stage}_{m}"] = mean(errors[m]) if rows else None
        result[f"victorias_{stage}_{m}"] = sum(
            all(round(error, 10) < round(errors[other][i], 10) for other in METHODS if other != m)
            for i, error in enumerate(errors[m]))


def write_table(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/modeling.ini")
    parser.add_argument("--output", type=Path, default=Path("data/modeling/evaluation"))
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--end", type=int, help="Último mes de prueba en formato AAAAMM")
    args = parser.parse_args()
    config = ConfigParser(interpolation=None)
    with open(args.config, encoding="utf-8") as stream:
        config.read_file(stream)
    database = Path(config["sqlite"]["path"])
    data = SQLiteForecastData(database)
    f = config["features"]
    settings = FeatureSettings(*(tuple(map(int, f[k].split(","))) for k in
                               ("price_lags", "moving_windows", "enso_lags")), f.getint("min_training_rows"))
    definitions = [ModelDefinition.from_config(config, name) for name in METHODS[1:]]
    last_observed = data.latest_price_month()
    end = last_observed if args.end is None else args.end
    if last_observed is None or not end or not 1 <= end % 100 <= 12 or end > last_observed:
        parser.error("El mes final debe existir dentro del histórico observado.")
    if args.workers < 1:
        parser.error("--workers debe ser positivo.")
    last = month_position(end)
    split = time_id(last - 6)
    schedule = defaultdict(list)
    for month in range(last - 17, last + 1):
        for series in data.prediction_series(time_id(month - 1)).values():
            schedule[series].append(month)
    tasks = [(s, months, database, settings, definitions) for s, months in schedule.items()]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        details = [row for batch in pool.map(evaluate, tasks) for row in batch]
    if not details:
        raise ValueError("Ningún mes tiene precios y pronósticos comparables.")
    details.sort(key=lambda r: (r["producto"], r["canton"], r["mes"]))
    grouped = defaultdict(list)
    for row in details:
        row["etapa"] = "validacion" if row["mes"] <= split else "prueba"
        grouped[row["canton"], row["producto"]].append(row)
    catalog = data.prediction_series(end)
    summary = []
    for canton, product in sorted(catalog, key=lambda key: (key[1], key[0])):
        rows = grouped[canton, product]
        result = dict(producto=product, canton=canton)
        for stage in ("validacion", "prueba"):
            metrics([r for r in rows if r["etapa"] == stage], stage, result)
        method = None
        if result["meses_validacion"] >= 8:
            method = min(METHODS, key=lambda m: round(result[f"mae_validacion_{m}"], 10))
        result["metodo_elegido"] = method
        sufficient = method is not None and result["meses_prueba"] >= 4
        result["estado"] = "evaluable" if sufficient else "evidencia insuficiente"
        result["mejora_mae_prueba"] = (
            result["mae_prueba_ultimo_precio"] - result[f"mae_prueba_{method}"] if sufficient else None)
        summary.append(result)
    args.output.mkdir(parents=True, exist_ok=True)
    write_table(args.output / "comparacion_por_serie.csv", summary)
    write_table(args.output / "pronosticos_mensuales.csv", details)
    print(f"{len(summary)} series; {len(details)} pronósticos comparables.")


if __name__ == "__main__":
    main()
