"""Cotizaciones diarias del INEC agrupadas por serie y mes de investigación."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from statistics import mean

from .products import normalize_product
from .packaging import normalize_packaging
from .market_prices import MarketPrice, normalize_number, normalize_text


def upper(value):
    return normalize_text(value, uppercase=True)


def investigation_day(row):
    try:
        if row["survey_date_text"]:
            return datetime.strptime(row["survey_date_text"].strip(), "%d/%m/%Y").date()
        if row["survey_date_spss"] is not None:
            return (datetime(1582, 10, 14) + timedelta(seconds=row["survey_date_spss"])).date()
    except (ValueError, OverflowError, TypeError):
        pass
    return None


def monthly_prices(rows):
    # La consulta entrega los casos en orden físico dentro de cada versión de archivo.
    places = defaultdict(set)
    for row in rows:
        if row["province"] and row["canton"] and row["market"]:
            places[upper(row["market"])].add(tuple(upper(row[k]) for k in ("market_type", "province", "canton")))
    daily = defaultdict(set)
    counts = Counter()
    current_file = block_market = None
    for row in rows:
        counts["filas_tool"] += 1
        if row["file_id"] != current_file:
            current_file, block_market = row["file_id"], None
        market = upper(row["market"])
        if market and market.startswith("MERCADO:"):
            block_market = market.partition(":")[2].strip() or None
        day = investigation_day(row)
        if day is None:
            counts["sin_fecha_o_encabezado"] += 1
            continue
        summary = row["survey_date_spss"] is not None
        if summary:
            market = block_market
        product = normalize_product(row["product"])
        if not market or not product:
            counts["sin_mercado_o_producto"] += 1
            continue
        kind, province, canton = (upper(row[k]) for k in ("market_type", "province", "canton"))
        if summary and len(places[market]) == 1:
            (kind, province, canton), = places[market]
        package, unit = normalize_packaging(row["packaging"]), upper(row["unit_of_measure"])
        usd = normalize_number(row["price_usd"]) if package else None
        kg = row["price_usd"] if summary and unit == "KG" else row["price_usd_per_kg"]
        kg = normalize_number(kg)
        usd = usd if usd and usd > 0 else None
        kg = kg if kg and kg > 0 else None
        if usd is None and kg is None:
            counts["sin_precio_positivo"] += 1
            continue
        series = MarketPrice(None, day.year, day.month, kind, market, "INEC_2014", province, canton,
                             product, package, row["quantity"], unit, None, None)
        daily[series, day].add((usd, kg))
        counts["filas_con_cotizacion"] += 1

    monthly = defaultdict(list)
    for (series, _), quotes in daily.items():
        if len(quotes) == 1:
            monthly[series].append(next(iter(quotes)))
        else:
            counts["dias_con_conflicto"] += 1
    result = []
    for series, quotes in monthly.items():
        prices = [v for v, _ in quotes if v is not None]
        kilos = [v for _, v in quotes if v is not None]
        result.append(replace(series, avg_price_usd=round(mean(prices), 3) if prices else None,
                              avg_price_usd_per_kg=round(mean(kilos), 3) if kilos else None))
    counts["series_mensuales"] = len(result)
    return result, counts
