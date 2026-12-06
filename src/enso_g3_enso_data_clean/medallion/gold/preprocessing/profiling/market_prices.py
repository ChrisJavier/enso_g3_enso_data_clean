"""Diagnóstico de cobertura, duplicados y distribución de precios."""

import pandas as pd

SERIES_FIELDS = [
    "prefix", "market_type", "province_code", "canton_code", "market_name",
    "prod_name", "packaging", "quantity", "unit_of_measure",
]
PRICE_FIELDS = ["avg_price_usd", "avg_price_usd_per_kg"]


def _price_distribution(values: pd.Series) -> dict[str, float | int | None]:
    positive = values[values > 0]
    statistics = positive.describe(percentiles=[0.25, 0.5, 0.75, 0.95])
    return {
        "no_positivos": int(values.le(0).sum()),
        **{
            name: float(statistics[name]) if pd.notna(statistics[name]) else None
            for name in ("min", "25%", "50%", "75%", "95%", "max")
        },
    }


def profile_price_dataframe(frame: pd.DataFrame) -> dict[str, object]:
    """Resume el DataFrame de Oro sin escribir ni alterar sus registros."""
    dated = frame.loc[frame["time_id"].notna()]
    position = dated["year"] * 12 + dated["month"] - 1
    coverage = (
        dated.assign(month_position=position)
        .groupby(SERIES_FIELDS, dropna=False)["month_position"]
        .agg(["min", "max", "nunique"])
    )
    gaps = coverage["max"] - coverage["min"] + 1 - coverage["nunique"]

    monthly_fields = [*SERIES_FIELDS, "time_id"]
    monthly_prices = dated.drop_duplicates(subset=[*monthly_fields, *PRICE_FIELDS])
    conflicts = monthly_prices.loc[monthly_prices.duplicated(monthly_fields, keep=False)]
    nulls = frame.isna().sum()
    periods = dated["month_start"].dropna()
    return {
        "filas": len(frame),
        "columnas": len(frame.columns),
        "periodos": {
            "desde": periods.min()[:7] if not periods.empty else None,
            "hasta": periods.max()[:7] if not periods.empty else None,
            "distintos": int(dated["time_id"].nunique()),
        },
        "filas_por_tipo_de_mercado": {
            str(kind): int(count)
            for kind, count in frame["market_type"].value_counts(dropna=False).items()
        },
        "series_comerciales": len(coverage),
        "series_con_meses_faltantes": int(gaps.gt(0).sum()),
        "meses_faltantes_dentro_de_cada_serie": int(gaps.sum()),
        "duplicados_exactos_adicionales": len(dated) - len(monthly_prices),
        "serie_mes_con_precios_distintos": len(conflicts.drop_duplicates(monthly_fields)),
        "filas_sin_canton": int(frame["canton_code"].isna().sum()),
        "filas_sin_enso": int(frame["enso_anomaly_celsius"].isna().sum()),
        "filas_con_enso_sin_fecha_de_disponibilidad": int(
            (frame["enso_anomaly_celsius"].notna() & frame["enso_available_on"].isna()).sum()
        ),
        "nulos_por_columna": {name: int(count) for name, count in nulls.items() if count},
        "distribucion_de_precios_positivos": {
            field: _price_distribution(frame[field]) for field in PRICE_FIELDS
        },
    }
