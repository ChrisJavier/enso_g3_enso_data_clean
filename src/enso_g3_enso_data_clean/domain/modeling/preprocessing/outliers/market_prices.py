"""Detección retrospectiva de precios extremos con referencias anteriores al mes."""

from math import isfinite

import pandas as pd

from enso_g3_enso_data_clean.domain.modeling.preprocessing.profiling.market_prices import SERIES_FIELDS

TARGET = "avg_price_usd_per_kg"


def validate_price_outliers(frame, window_months, min_months, multiplier):
    """Calcula límites de Tukey por serie sobre meses calendario, sin modificar precios."""
    if not 4 <= min_months <= window_months or not isfinite(multiplier) or multiplier <= 0:
        raise ValueError("Revisa la ventana, el mínimo de meses (al menos 4) y el factor IQR.")
    data = frame[["id", *SERIES_FIELDS, "time_id", TARGET]].copy().reset_index(drop=True)
    data["estado"] = "sin_precio_o_periodo"
    for col in ("meses_referencia", "limite_inferior", "limite_superior"):
        data[col] = float("nan")
    valid = data.time_id.notna() & data[TARGET].gt(0) & data[TARGET].lt(float("inf"))
    for _, group in data[valid].groupby(SERIES_FIELDS, dropna=False, sort=False):
        month = (group.time_id // 100 * 12 + group.time_id % 100 - 1).astype(int)
        monthly = group[TARGET].groupby(month).agg(["min", "max"])
        conflict = monthly["min"].ne(monthly["max"])
        # Un mes con precios contradictorios tampoco sirve de referencia futura.
        observed = monthly["min"].mask(conflict)
        calendar = observed.reindex(range(observed.index.min(), observed.index.max() + 1))
        history = calendar.shift(1).rolling(window_months, min_periods=min_months)
        q1, q3 = history.quantile(.25), history.quantile(.75)
        spread = q3 - q1
        lower = month.map(q1 - multiplier * spread)
        upper = month.map(q3 + multiplier * spread)
        status = pd.Series("en_rango", index=group.index)
        status.loc[group[TARGET].lt(lower)] = "bajo"
        status.loc[group[TARGET].gt(upper)] = "alto"
        status.loc[month.map(spread).eq(0)] = "rango_intercuartil_cero"
        status.loc[lower.isna()] = "historial_insuficiente"
        status.loc[month.map(conflict)] = "precios_contradictorios"
        counts = calendar.shift(1).rolling(window_months, min_periods=0).count()
        data.loc[group.index, "meses_referencia"] = month.map(counts)
        data.loc[group.index, "limite_inferior"] = lower
        data.loc[group.index, "limite_superior"] = upper
        data.loc[group.index, "estado"] = status
    flags = data.estado.isin(["alto", "bajo"])
    evaluated = int((flags | data.estado.eq("en_rango")).sum())
    return data.loc[flags], {
        "objetivo": TARGET, "ventana_meses": window_months, "minimo_meses": min_months,
        "factor_iqr": multiplier, "filas": len(data), "evaluadas": evaluated,
        "sin_evaluar": len(data) - evaluated, "senaladas": int(flags.sum()),
        "porcentaje_sobre_evaluadas": 100 * int(flags.sum()) / evaluated if evaluated else None,
        "por_estado": data.estado.value_counts().to_dict(),
    }
