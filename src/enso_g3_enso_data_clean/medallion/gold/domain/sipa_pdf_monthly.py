"""Precios mensuales en USD por presentación de los boletines mayoristas."""

import re
from collections import Counter, defaultdict
from decimal import Decimal

from .products import normalize_product
from .market_prices import normalize_month, normalize_text, normalize_year


PRODUCTS = {
    "limonsutil": "Limon sutil", "papasuperchola": "Papa superchola",
    "arrozpiladonaturalgranolargo": "Arroz pilado natural grano largo", "pimiento": "Pimiento",
}


def package_label(value, product):
    label = normalize_text(value, uppercase=True) or ""
    # Variantes OCR contrastadas con los renglones impresos de estas variedades.
    if label == "QQ" or (
        product in ("Papa superchola", "Arroz pilado natural grano largo")
        and label in {"GQ", "GG", "GA", "QA"}
    ):
        return "QUINTAL"
    if product == "Limon sutil":
        label = {"MALLA APROX. 9516": "MALLA APROX. 95 LB", "MALLA APROX. 951": "MALLA APROX. 95 LB",
                 "MALLA APROX. 95B": "MALLA APROX. 95 LB", "MALLA APROX. 80B": "MALLA APROX. 80 LB"}.get(label, label)
    match = re.fullmatch(r"(QUINTAL|MALLA|SACO) APROX\.?\s*(\d+(?:[.,]\d+)?)\s*[LI1]B", label)
    if match:
        kind, weight = match.groups()
        weight = weight.replace(",", ".")
        if kind == "QUINTAL" and Decimal(weight) == 100:
            return "QUINTAL"
        return f"{kind} APROX. {weight} LB"
    return None


def monthly_prices(rows):
    """Devuelve un valor por mes, provincia, variedad y presentación verificables."""
    slots = defaultdict(lambda: defaultdict(set))
    counts = Counter()
    for row in rows:
        counts["filas_tool"] += 1
        if row["reading_status"] != "candidato" or row["period_status"] != "coincide":
            counts["filas_en_revision"] += 1
            continue
        year, month = normalize_year(row["year"]), normalize_month(row["month"])
        header = (row["current_column"] or "").strip().lower()
        match = re.fullmatch(r"([a-z]+)(q[12])?", header)
        fortnight = row["fortnight"]
        if not (year and month and match and normalize_month(match[1]) == month
                and fortnight in ("primera", "segunda")):
            counts["periodo_invalido"] += 1
            continue
        half = "q1" if fortnight == "primera" else "q2"
        if match[2] and match[2] != half:
            counts["periodo_invalido"] += 1
            continue
        slot = match[2] or ("cierre" if half == "q2" else "q1")
        label = normalize_text(row["product"]) or ""
        product = PRODUCTS.get(re.sub(r"[^a-z]", "", label.lower()))
        if product is None and label.partition(" ")[0].lower() in {"limon", "papa", "arroz", "pimiento"}:
            product = label
        packaging = package_label(row["packaging"], product)
        province = normalize_text(row["province"], uppercase=True)
        if not (product and packaging and province):
            counts["identidad_pendiente"] += 1
            continue
        price = (row["current_price"] or "").strip().replace(",", ".")
        if not re.fullmatch(r"\d+\.\d{2}", price) or Decimal(price) <= 0:
            counts["sin_cotizacion_valida"] += 1
            continue
        values = slots[year, month, province, normalize_product(product), packaging][slot]
        amount = Decimal(price)
        if amount in values:
            counts["reimpresiones_iguales"] += 1
        values.add(amount)

    monthly = {}
    for key, periods in slots.items():
        closing = periods.get("cierre", set())
        if len(closing) == 1:
            monthly[key] = next(iter(closing))
            counts["cierres_publicados"] += 1
        elif any(len(values) > 1 for values in periods.values()):
            counts["series_con_conflicto"] += 1
        elif periods.keys() >= {"q1", "q2"}:
            monthly[key] = (next(iter(periods["q1"])) + next(iter(periods["q2"]))) / 2
            counts["promedios_dos_quincenas"] += 1
        else:
            counts["series_incompletas"] += 1
    return monthly, counts
