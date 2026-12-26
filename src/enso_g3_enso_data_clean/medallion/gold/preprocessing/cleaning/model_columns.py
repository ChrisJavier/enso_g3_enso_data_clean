"""Audita las columnas analíticas según su uso en el pronóstico mensual."""

import pandas as pd


def validate_model_columns(frame: pd.DataFrame, *, with_enso: bool) -> dict:
    groups = [
        ("seleccion_serie", "Identifica el mercado, producto y presentación configurados.",
         ("prefix", "market_type", "market_name", "canton_code", "prod_name", "packaging",
          "quantity", "unit_of_measure")),
        ("periodo", "Ordena la serie y permite derivar rezagos y estacionalidad.", ("time_id",)),
        ("objetivo", "Precio objetivo en USD/kg. Su historial alimenta los rezagos.",
         ("avg_price_usd_per_kg",)),
        ("selector_enso", "Identifica el indicador climático y su versión.",
         ("enso_source", "enso_index", "enso_region", "enso_version")),
        ("predictor_enso", "Aporta la anomalía publicada al origen del pronóstico.",
         ("enso_anomaly_celsius",)),
        ("disponibilidad_enso", "Verifica la ventana y la publicación antes de usar la anomalía.",
         ("enso_window_end", "enso_available_on")),
        ("excluir", "Identificador técnico de la observación.", ("id",)),
        ("excluir", "Referencia al catálogo de mercados.", ("market_id", "product_id")),
        ("excluir", "El calendario mensual se obtiene de time_id.",
         ("year", "month", "quarter", "month_name", "month_start", "month_end")),
        ("excluir", "Los modelos actuales seleccionan la ubicación por canton_code.",
         ("catalog_year", "province_code", "province", "canton")),
        ("excluir", "Los modelos actuales no usan conteos de parroquias.",
         ("parish_count", "rural_parish_count", "urban_parish_count", "canton_seat_count")),
        ("excluir", "Precio por presentación del mismo periodo que el objetivo.",
         ("avg_price_usd",)),
        ("excluir", "El modelo climático usa la anomalía y controla el fin de la ventana.",
         ("enso_phase", "enso_window_start")),
    ]
    columns = {}
    required = []
    for role, reason, names in groups:
        if role.endswith("_enso") and not with_enso:
            role, reason = "excluir", "Esta variante usa únicamente el historial de precios."
        for name in names:
            if role != "excluir":
                required.append(name)
            columns[name] = {"uso": role, "motivo": reason}
    for name in frame.columns.difference(columns):
        columns[name] = {"uso": "revisar", "motivo": "Columna pendiente de clasificación."}
    return {
        "requeridas": required,
        "excluidas": [name for name in frame if columns[name]["uso"] == "excluir"],
        "ausentes": [name for name in required if name not in frame],
        "requeridas_sin_datos": [name for name in required if name in frame and not frame[name].count()],
        "columnas": columns,
    }
