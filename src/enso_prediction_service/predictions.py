"""Validación de la consulta e inferencia con el modelo del corte."""

import math
import pickle
import re
import sqlite3
from dataclasses import replace
from datetime import date

from enso_g3_enso_data_clean.domain.forecasting import EnsoObservation, month_end, month_position, time_id
from enso_g3_enso_data_clean.medallion.gold.domain.markets import canonical_market_name
from enso_g3_enso_data_clean.medallion.gold.domain.products import normalize_product


class RequestError(ValueError):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def iso_date(value, code):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise RequestError(code, "Se requiere una fecha válida en formato AAAA-MM-DD.")


def climate_inputs(payload, origin, names):
    if not isinstance(payload, dict) or set(payload) != {"lag_1", "lag_2"}:
        raise RequestError("invalid_enso", "Se requieren lag_1 y lag_2.")
    observations = []
    for lag in (1, 2):
        row = payload[f"lag_{lag}"]
        keys = {"month", "nino_1_2_c", "nino_3_4_c", "available_on"}
        if not isinstance(row, dict) or set(row) != keys:
            raise RequestError("invalid_enso", f"Campos inválidos en lag_{lag}.")
        month = origin - lag
        end = month_end(month)
        publication = iso_date(row["available_on"], "invalid_enso")
        if row["month"] != end.isoformat()[:7] or not end <= publication <= month_end(origin):
            raise RequestError("invalid_enso", f"Mes o fecha de disponibilidad inválidos en lag_{lag}.")
        for field, name in zip(("nino_1_2_c", "nino_3_4_c"), names, strict=True):
            value = row[field]
            if type(value) not in (float, int) or not -float("inf") < value < float("inf"):
                raise RequestError("invalid_enso", f"{field} debe ser un número finito.")
            observations.append(EnsoObservation(month, value, end, publication, name))
    return tuple(observations)


def predict(registry, params, climate):
    indices = tuple(registry.config[s]["index_name"] for s in ("enso:nino12", "enso:nino34"))
    required = {"target_date", "province_code", "canton_code", "product"}
    if climate:
        required.add("enso")
    if not isinstance(params, dict) or not required <= params.keys() <= required | {"algorithm"}:
        raise RequestError("invalid_request", "Verifica los campos obligatorios de esta ruta.")
    algorithm = params.get("algorithm", "random_forest")
    if algorithm not in ("random_forest", "xgboost"):
        raise RequestError("invalid_request", "Algoritmo no admitido.")
    day = iso_date(params["target_date"], "invalid_request")
    if day.year < 2:
        raise RequestError("invalid_request", "Fecha fuera del rango de los modelos.")
    origin = month_position(day.year * 100 + day.month) - 1
    province, canton = params["province_code"], params["canton_code"]
    if not (isinstance(canton, str) and re.fullmatch("[0-9]{4}", canton) and province == canton[:2]):
        raise RequestError("invalid_geography", "Provincia y cantón deben ser códigos INEC compatibles.")
    product = params["product"]
    if not isinstance(product, str) or not product.strip():
        raise RequestError("invalid_request", "Se requiere el nombre canónico del producto.")
    catalog = registry.series_at(time_id(origin))
    series = catalog.get((canton, product)) or catalog.get((canton, normalize_product(product)))
    if series is None:
        raise RequestError("unsupported_series", "Serie sin cobertura.", 404)
    enso = climate_inputs(params["enso"], origin, indices) if climate else ()
    variant = "with_enso" if climate else "without_enso"
    try:
        fitted = registry.load(series, algorithm, variant, origin)
    except FileNotFoundError:
        raise RequestError("model_not_available_for_cutoff", "No hay modelo para esa variante y corte.", 409)
    except (OSError, pickle.UnpicklingError, EOFError, ImportError, AttributeError):
        raise RequestError("model_unavailable", "No se pudo cargar el modelo.", 503)
    context = replace(fitted.context, enso=enso)
    same_market = canonical_market_name(fitted.series.market_name) == canonical_market_name(series.market_name)
    if (context.origin_month != origin or context.target_month != origin + 1
            or not same_market or replace(fitted.series, market_name=series.market_name) != series
            or fitted.algorithm != algorithm
            or fitted.indices != (indices if climate else ())):
        raise RequestError("model_unavailable", "El modelo no coincide con el registro.", 503)
    price = fitted.predict(context)
    if price is None:
        raise RequestError("insufficient_history", "Faltan observaciones para los rezagos.", 409)
    if not math.isfinite(price):
        raise RequestError("model_unavailable", "El modelo produjo un precio no finito.", 503)
    try:
        actual = dict(registry.data.prices(series)).get(day.year * 100 + day.month)
    except sqlite3.Error:
        raise RequestError("model_unavailable", "No se pudo consultar la serie.", 503)
    return dict(province_code=province, canton_code=canton, product=series.product, market_name=series.market_name,
                source=series.prefix, algorithm=algorithm, variant=variant, model_version=fitted.version,
                training_end_month=month_end(max(context.prices)).isoformat()[:7],
                origin_month=month_end(origin).isoformat()[:7], target_month=day.isoformat()[:7],
                unit="USD/kg", predicted_price=round(price, 3), observed_price=actual)
