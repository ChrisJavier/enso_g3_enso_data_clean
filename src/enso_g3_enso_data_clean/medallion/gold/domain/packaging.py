"""Presentaciones comerciales. Los pesos aproximados y el contenido distinguen series."""

import re
from decimal import Decimal, ROUND_HALF_UP
from typing import NamedTuple

from .market_prices import normalize_text


UNSPECIFIED = "SIN ESPECIFICAR"
ALIASES = {
    "CAJAS": "CAJA",
    "GAVETAS": "GAVETA",
    "UNITARIO": "UNIDAD",
    "UNITARIA": "UNIDAD",
    "UNIDADES": "UNIDAD",
    "SACOS": "SACO",
    "MALLAS": "MALLA",
    "CARTONES": "CARTON",
    "QUINTALES": "QUINTAL",
    "QQ": "QUINTAL",
    "KILOGRAMO": "KG",
    "KILOGRAMOS": "KG",
}


def normalize_packaging(value):
    label = normalize_text(value, uppercase=True) if isinstance(value, str) else None
    return ALIASES.get(label, label)


KG_PER_LB = Decimal("0.45359237")


class Presentation(NamedTuple):
    packaging: str
    quantity: float | None
    unit_of_measure: str | None
    weight_kg: float | None
    weight_lb: float | None
    unit_count: int | None
    conversion_method: str
    is_approximate: int


def presentation(value, quantity=None, unit=None, prefix=None):
    """Conserva el peso declarado y distingue aproximaciones, conteos y ausencias."""
    label = normalize_packaging(value) or UNSPECIFIED
    unit = normalize_text(unit, uppercase=True)
    unit = {"LB": "LIBRA", "LIBRAS": "LIBRA", "KILOGRAMOS": "KG", "KILOGRAMO": "KG"}.get(unit, unit)
    count = None
    method = "DECLARED"
    match = re.fullmatch(r"(.+) \((\d+) UNIDADES\)", label)
    if match:
        label, count = match[1], int(match[2])
    if label in ("KG", "LIBRA"):
        unit = unit or label
        label = "VENTA POR PESO"
    match = re.fullmatch(r"(.+) APROX\.?\s*(\d+(?:[.,]\d+)?)\s*(LB|KG)", label)
    if match:
        label = match[1]
        if quantity is None:
            quantity = match[2].replace(",", ".")
            unit = "LIBRA" if match[3] == "LB" else "KG"
            method = "APPROX_LABEL"
    elif prefix == "SIPA_PDF" and label == "QUINTAL" and quantity is None:
        # Misma referencia nominal que la conciliación PDF/Excel, exclusiva de SIPA.
        quantity, unit, method = 100, "LIBRA", "NOMINAL_SIPA"
    if unit not in (None, "KG", "LIBRA"):
        raise ValueError(f"Unidad de peso desconocida: {unit}")
    if quantity is None:
        method = "COUNT_ONLY" if count else "NO_WEIGHT"
        return Presentation(label, None, unit, None, None, count, method, 0)
    amount = Decimal(str(quantity))
    if not amount.is_finite() or amount <= 0 or unit is None:
        raise ValueError(f"Peso inválido: {quantity} {unit}")
    kg = amount if unit == "KG" else amount * KG_PER_LB
    lb = amount if unit == "LIBRA" else amount / KG_PER_LB

    def rounded(number):
        return float(number.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))

    return Presentation(label, rounded(amount), unit, rounded(kg), rounded(lb), count,
                        method, int(method in ("APPROX_LABEL", "NOMINAL_SIPA")))
