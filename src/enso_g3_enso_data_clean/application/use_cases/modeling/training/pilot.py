"""Ajuste final por mercado con los precios SIPA disponibles en el corte."""

from dataclasses import dataclass
from math import isfinite

from enso_g3_enso_data_clean.application.ports.forecasting import Regressor
from enso_g3_enso_data_clean.application.use_cases.modeling.training.tabular_forecast import TabularForecaster
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings, forecast_features
from enso_g3_enso_data_clean.domain.forecasting import (
    ForecastContext, LastObservedPrice, MarketSeries, month_position, time_id,
)


@dataclass
class FittedPilot:
    series: MarketSeries
    selected_model: str
    settings: FeatureSettings
    context: ForecastContext
    regressors: dict[str, Regressor]

    def predict(self):
        ctx = self.context
        predictions = {"ultimo_precio": LastObservedPrice().forecast(ctx)}
        features = forecast_features(ctx, ctx.origin_month, ctx.target_month, self.settings, ())
        for name, regressor in self.regressors.items():
            predictions[name] = float(regressor.predict([features[0]])[0]) if features else None
        return {
            "series": self.series, "selected_model": self.selected_model,
            "origin": time_id(ctx.origin_month), "target": time_id(ctx.target_month),
            "unit": "USD/kg", "observations": len(ctx.prices), "predictions": predictions,
            "status": "ok" if features else "historial_incompleto_para_rezagos_o_ventanas",
        }


def fit_pilot(series, rows, selected, settings, builders):
    prices = {}
    for period, value in rows:
        if value is None or not isfinite(value) or value <= 0:
            continue
        month = month_position(period)
        if month in prices and prices[month] != value:
            raise ValueError(f"Precios incompatibles en {period} para {series.market_name}.")
        prices[month] = value
    if not prices or selected not in {"ultimo_precio", *builders}:
        raise ValueError(f"Revisa la serie y el modelo seleccionado para {series.market_name}.")
    origin = max(prices)
    context = ForecastContext(origin + 1, origin, prices, ())
    regressors = {}
    for name, builder in builders.items():
        regressor = TabularForecaster(name, builder, settings).fit(context)
        if regressor is None:
            raise ValueError(f"Historial insuficiente para entrenar {name} en {series.market_name}.")
        regressors[name] = regressor
    return FittedPilot(series, selected, settings, context, regressors)
