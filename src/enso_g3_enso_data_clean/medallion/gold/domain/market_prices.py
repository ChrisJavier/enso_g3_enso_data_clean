"""Modelo y reglas de normalización de precios de mercados."""

import re
from dataclasses import dataclass
from math import isfinite
from unicodedata import normalize

MONTH_NAMES = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
MONTHS = {name: number for number, name in enumerate(MONTH_NAMES, start=1)}
MONTHS["setiembre"] = 9
NULL_MARKERS = {"", "-", "–", "—", "na", "n/a", "nan", "null", "none", "s/d", "sin dato", "sin datos"}
PRODUCT_ALIASES = {"Papa super chola": "Papa superchola"}
UPPERCASE_FIELDS = (
    "province", "canton", "market_name", "market_type", "packaging", "unit_of_measure",
)
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:[.,][0-9]*)?|[.,][0-9]+)(?:[eE][+-]?[0-9]+)?")


@dataclass(frozen=True)
class MarketPrice:
    id: int | None
    year: int | None
    month: int | None
    market_type: str | None
    market_name: str | None
    prefix: str
    province: str | None
    canton: str | None
    prod_name: str | None
    packaging: str | None
    quantity: float | None
    unit_of_measure: str | None
    avg_price_usd: float | None
    avg_price_usd_per_kg: float | None


def is_missing(value: object) -> bool:
    return value is None or (
        isinstance(value, str) and " ".join(normalize("NFKC", value).split()).casefold() in NULL_MARKERS
    )


def normalize_prefix(prefix: str) -> str:
    origin = prefix.strip().upper()
    if not origin:
        raise ValueError("El prefijo de la fuente es obligatorio.")
    return origin


def normalize_text(value: object, *, uppercase: bool = False) -> str | None:
    if not isinstance(value, str) or is_missing(value):
        return None
    # Quita el acento agudo y conserva la ñ.
    text = normalize("NFC", normalize("NFD", value).replace("\u0301", ""))
    text = " ".join(text.split())
    return (text.upper() if uppercase else text.capitalize()) or None


def normalize_number(value: object) -> float | None:
    if isinstance(value, str) and NUMBER.fullmatch(value.strip()):
        value = value.strip().replace(",", ".")
    elif type(value) not in (int, float):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if isfinite(number) else None


def normalize_decimal(value: object) -> float | None:
    number = normalize_number(value)
    return round(number, 3) if number is not None else None


def normalize_year(value: object) -> int | None:
    number = normalize_number(value)
    if number is not None and number.is_integer() and 1 <= number <= 9999:
        return int(number)
    return None


def normalize_month(value: object) -> int | None:
    name = normalize_text(value)
    if name and name.casefold() in MONTHS:
        return MONTHS[name.casefold()]
    number = normalize_number(value)
    if number is not None and number.is_integer() and 1 <= number <= 12:
        return int(number)
    return None
