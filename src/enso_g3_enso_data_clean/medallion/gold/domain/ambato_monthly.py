"""Precio mensual por producto, presentación y peso declarado en Ambato."""

from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation

from .products import normalize_product
from .packaging import normalize_packaging
from .market_prices import MarketPrice, normalize_text


def positive_decimal(value):
    try:
        number = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number > 0 else None


def monthly_prices(rows, market, province, canton, *, prefix="MMAMB"):
    daily = defaultdict(set)
    counts = Counter()
    for row in rows:
        counts["filas_tool"] += 1
        if row["extraction_status"] != "extracted":
            counts["en_revision"] += 1
            continue
        try:
            day = date.fromisoformat(row["register_date"])
        except (TypeError, ValueError):
            counts["fecha_invalida"] += 1
            continue
        product = normalize_product((row["product"] or "").replace("-\n", ""))
        packaging = normalize_packaging(row["packaging"])
        price = positive_decimal(row["price"])
        if not product or not packaging or price is None:
            counts["sin_producto_presentacion_o_precio"] += 1
            continue
        weight = positive_decimal(row["weight_kg"])
        series = MarketPrice(None, day.year, day.month, "MAYORISTA", market, prefix, province, canton,
                             product, packaging,
                             float(weight) if weight is not None else None,
                             "KG" if weight is not None else None, None, None)
        quotes = daily[series, day]
        if price in quotes:
            counts["repeticiones"] += 1
        quotes.add(price)

    monthly = defaultdict(list)
    for (series, _), quotes in daily.items():
        if len(quotes) == 1:
            monthly[series].append(next(iter(quotes)))
        else:
            counts["dias_serie_con_conflicto"] += 1
    result = []
    for series, prices in monthly.items():
        average = sum(prices) / len(prices)
        per_kg = average / Decimal(str(series.quantity)) if series.quantity is not None else None
        result.append(replace(series, avg_price_usd=float(round(average, 3)),
                              avg_price_usd_per_kg=float(round(per_kg, 3)) if per_kg is not None else None))
    counts["series_mensuales"] = len(result)
    return result, counts
