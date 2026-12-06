"""Bosque compartido entre mercados, con cortes cronológicos comunes."""

from dataclasses import dataclass
from math import isfinite, sqrt
from statistics import mean

from enso_g3_enso_data_clean.domain.forecasting import ForecastContext, month_position, time_id
from enso_g3_enso_data_clean.domain.forecast_features import forecast_features


def observed_prices(rows):
    prices = {}
    for period, price in rows:
        if price is None or not isfinite(price) or price <= 0:
            continue
        month = month_position(period)
        if month in prices and prices[month] != price:
            raise ValueError(f"Hay precios incompatibles en {period}.")
        prices[month] = price
    if not prices:
        raise ValueError("Mercado sin precios para los filtros configurados.")
    return prices


def market_features(markets, name, history, target, settings):
    context = ForecastContext(target, target - 1, history, ())
    values = forecast_features(context, target - 1, target, settings, ())
    if values is None:
        return None
    return values[0] + [int(market == name) for market in markets]


@dataclass
class SharedMarketModel:
    estimator: object
    settings: object
    markets: dict
    histories: dict

    def predict(self):
        origin = max(max(history) for history in self.histories.values())
        results = {}
        for name, history in self.histories.items():
            features = market_features(self.markets, name, history, origin + 1, self.settings)
            results[name] = {
                "market": self.markets[name].market_name,
                "ultimo_precio": history.get(origin),
                "random_forest": float(self.estimator.predict([features])[0]) if features else None,
            }
        return {"origin": time_id(origin), "target": time_id(origin + 1),
                "unit": "USD/kg", "markets": results}


def fit_and_evaluate(markets, histories, settings, build, stages, months):
    samples = []
    for name, history in histories.items():
        for target, price in sorted(history.items()):
            past = {m: v for m, v in history.items() if m < target}
            features = market_features(markets, name, past, target, settings)
            if features is not None:
                samples.append((target, name, features, price))

    def fit(rows):
        estimator = build()
        estimator.fit([row[2] for row in rows], [row[3] for row in rows])
        return estimator

    if len(samples) < settings.min_training_rows:
        raise ValueError("Historial de entrenamiento conjunto insuficiente.")
    report = {}
    for stage, end in stages.items():
        errors = {name: [] for name in markets}
        for target in range(end - months + 1, end + 1):
            train = [row for row in samples if row[0] < target]
            test = [row for row in samples if row[0] == target
                    and {target - 12, target - 1}.issubset(histories[row[1]])]
            if not test or len(train) < settings.min_training_rows:
                continue
            estimator = fit(train)
            for _, name, features, actual in test:
                history = histories[name]
                differences = [abs(v - history[m - 12]) for m, v in history.items()
                               if m < target and m - 12 in history]
                scale = mean(differences) if differences else None
                shared = float(estimator.predict([features])[0])
                errors[name].append((abs(actual - shared), abs(actual - history[target - 1]), scale))
        report[stage] = {}
        for name, rows in errors.items():
            scores = {}
            for i, model in enumerate(("random_forest", "ultimo_precio")):
                scaled = [r[i] / r[2] for r in rows if r[2]]
                scores[model] = {
                    "mae": mean(r[i] for r in rows) if rows else None,
                    "rmse": sqrt(mean(r[i] ** 2 for r in rows)) if rows else None,
                    "mase": mean(scaled) if scaled else None,
                }
            report[stage][name] = {"evaluated": len(rows), "skipped": months - len(rows), **scores}
    return SharedMarketModel(fit(samples), settings, markets, histories), report
