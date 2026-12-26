"""Limpieza reproducible de la tabla analítica de mercados con pandas."""

import pandas as pd

from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import NULL_MARKERS
from ...domain.products import normalize_product
from ...domain.packaging import normalize_packaging

MARKET = ["prefix", "market_type", "market_name"]
GEO = ["catalog_year", "province_code", "province", "canton_code", "canton"]
PACK = ["packaging", "quantity", "unit_of_measure"]
TIME = ["year", "month", "quarter", "month_name", "month_start", "month_end"]
PARISH = ["parish_count", "urban_parish_count", "rural_parish_count", "canton_seat_count"]
ENSO = ["enso_source", "enso_index", "enso_region", "enso_version", "enso_phase",
        "enso_anomaly_celsius", "enso_window_start", "enso_window_end", "enso_available_on"]
PRICES = ["avg_price_usd", "avg_price_usd_per_kg"]
INTEGER = {"id", "time_id", "catalog_year", "year", "month", "quarter", *PARISH}
DECIMAL = {"quantity", *PRICES, "enso_anomaly_celsius"}
DATES = {"month_start", "month_end", "enso_window_start", "enso_window_end", "enso_available_on"}
UPPER = {*MARKET, "province", "canton", "packaging", "unit_of_measure"}
FIELDS = ["id", *MARKET, *GEO, "prod_name", *PACK, *PRICES, "time_id", *TIME, *PARISH, *ENSO]


def _normalize(name, values):
    text = values.astype("string").str.normalize("NFKC").str.strip().str.replace(
        r"\s+", " ", regex=True
    )
    text = text.mask(text.str.casefold().isin(NULL_MARKERS))
    if name in INTEGER | DECIMAL:
        result = pd.to_numeric(text, errors="coerce").astype("Float64")
        result = result.mask(result.abs().eq(float("inf")))
        if name in INTEGER:
            result = result.where(result.mod(1).eq(0) & result.abs().lt(2**63)).astype("Int64")
        if name in {"id", "year", "time_id", "catalog_year", "quantity", *PRICES}:
            result = result.where(result.gt(0))
        if name in PARISH:
            result = result.where(result.ge(0))
        if name in {"quarter", "month"}:
            result = result.where(result.between(1, 4 if name == "quarter" else 12))
        if name == "time_id":
            result = result.where((result // 100).between(1, 9999) & (result % 100).between(1, 12))
    elif name in DATES:
        result = pd.to_datetime(text, format="%Y-%m-%d", errors="coerce").dt.strftime(
            "%Y-%m-%d"
        ).astype("string")
    elif name in {"province_code", "canton_code"}:
        width = 2 if name == "province_code" else 4
        result = text.where(text.str.fullmatch(rf"[0-9]{{{width}}}"))
    elif name == "packaging":
        result = text.map(normalize_packaging).astype("string")
    elif name in UPPER:
        result = text.str.upper()
    elif name == "prod_name":
        result = text.map(normalize_product).astype("string")
    else:
        result = text
    return result, text


def _candidates(donors, targets, keys, fields, minimum):
    """Una sola tupla completa por patrón. Un empate deja el patrón sin candidato."""
    observations = donors.dropna(subset=[*keys, *fields])
    counts = observations.groupby([*keys, *fields], sort=False).size().rename("support").reset_index()
    counts["alternatives"] = counts.groupby(keys, sort=False)["support"].transform("size")
    choices = counts.drop_duplicates(keys).copy()
    usable = choices.alternatives.eq(1) & choices.support.ge(minimum)
    choices.loc[~usable, [*fields, "support"]] = pd.NA
    matched = targets[keys].merge(choices, how="left", on=keys, validate="many_to_one")
    matched.index = targets.index
    return matched


def _validate_geography(frame):
    known = frame.dropna(subset=["time_id", *MARKET, *GEO])
    months = sorted(known.time_id.unique())
    cutoff = months[int(len(months) * .8)] if months else None
    targets = known.loc[known.time_id.ge(cutoff)] if months else known
    donors = known.loc[known.time_id.lt(cutoff)] if months else known
    matches = _candidates(donors, targets, MARKET, GEO, 2)
    predicted = matches.support.notna()
    correct = matches[GEO].eq(targets[GEO]).fillna(False).all(axis=1) & predicted
    return {"desde_time_id": int(cutoff) if months else None, "evaluados": len(targets),
            "predichos": int(predicted.sum()), "aciertos": int(correct.sum()),
            "precision": float(correct.sum() / predicted.sum()) if predicted.any() else None,
            "cobertura": float(predicted.mean()) if len(targets) else None}


def clean_prices(frame):
    """Devuelve una copia limpia y métricas. Los donantes son observaciones originales."""
    absent = sorted(set(FIELDS) - set(frame))
    if absent:
        raise ValueError(f"Columnas ausentes en la tabla analítica: {', '.join(absent)}")
    clean = frame.copy().reset_index(drop=True)
    stats = {}
    for name in FIELDS:
        original = clean[name]
        normalized, text = _normalize(name, original)
        stats[name] = {
            "nulos_iniciales": int(original.isna().sum()),
            "marcadores_vacios": int((original.notna() & text.isna()).sum()),
            "invalidos": int((text.notna() & normalized.isna()).sum()),
            "normalizados": int((normalized.notna() & original.astype("string").ne(
                normalized.astype("string")
            )).sum()),
            "imputados": 0, "conflictos_con_patron": 0, "faltantes_con_patron_ambiguo": 0,
        }
        clean[name] = normalized

    donors = clean.copy()
    validation = _validate_geography(donors)
    rules = [
        (["year", "month"], ["time_id"], 1),
        (["time_id"], TIME, 1),
        (["prefix", "market_name"], ["market_type"], 2),
        (MARKET, GEO, 2),
        (["catalog_year", "canton_code"], PARISH, 1),
        ([*MARKET, "prod_name"], PACK, 2),
    ]
    rules.extend((["time_id"], [field], 1) for field in ENSO)
    series = [*MARKET, "province_code", "canton_code", "prod_name", *PACK, "time_id"]
    rules.append((series, PRICES, 1))
    audit = []
    for keys, fields, minimum in rules:
        matches = _candidates(donors, clean, keys, fields, minimum)
        disagrees = clean[fields].notna() & matches[fields].notna() & clean[fields].ne(matches[fields])
        compatible = matches.support.notna() & ~disagrees.any(axis=1)
        for field in fields:
            fill = clean[field].isna() & compatible
            stats[field]["faltantes_con_patron_ambiguo"] += int(
                (clean[field].isna() & matches.alternatives.gt(1)).sum()
            )
            if fill.any():
                evidence = clean.loc[fill, ["id", *keys]].copy()
                evidence["columna"] = field
                evidence["candidato"] = matches.loc[fill, field]
                evidence["registros_de_apoyo"] = matches.loc[fill, "support"].astype(int)
                audit.extend(evidence.to_dict("records"))
            clean.loc[fill, field] = matches.loc[fill, field]
            stats[field]["imputados"] += int(fill.sum())
            stats[field]["conflictos_con_patron"] += int(disagrees[field].sum())

    for field, metrics in stats.items():
        metrics["nulos_finales"] = int(clean[field].isna().sum())
        metrics["completitud"] = float(clean[field].notna().mean()) if len(clean) else None
    totals = {key: sum(m[key] for m in stats.values()) for key in next(iter(stats.values()))
              if key != "completitud"}
    totals.update(filas=len(clean), columnas=len(stats), filas_con_nulos=int(
        clean[FIELDS].isna().any(axis=1).sum()), ids_duplicados=int(
        clean.id.dropna().duplicated().sum()))
    return clean, {"columnas": stats, "total": totals, "validacion_geografia": validation,
                   "detalle_imputaciones": audit}
