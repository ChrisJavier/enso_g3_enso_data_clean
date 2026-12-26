"""Secuencia de extracción y diagnóstico de precios para Domain."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import (
    UPPERCASE_FIELDS,
    MarketPrice,
    is_missing,
    normalize_decimal,
    normalize_month,
    normalize_prefix,
    normalize_text,
    normalize_year,
)

from ..domain.products import normalize_product
from ..domain.packaging import normalize_packaging

TEXT_FIELDS = (
    "market_type", "market_name", "province", "canton",
    "prod_name", "packaging", "unit_of_measure",
)
NUMERIC_FIELDS = ("quantity", "avg_price_usd", "avg_price_usd_per_kg")
INPUT_FIELDS = ("year", "month", *TEXT_FIELDS, *NUMERIC_FIELDS)


@dataclass
class MarketPriceExtraction:
    records: list[MarketPrice]
    missing: Counter[str]
    invalid: Counter[str]
    non_positive: Counter[str]
    duplicates: int
    numeric_ranges: dict[str, tuple[float, float]]


def normalize_market_prices(
    rows: Iterable[Mapping[str, object]], *, prefix: str
) -> MarketPriceExtraction:
    """Devuelve los objetos de Domain y un diagnóstico, sin escribir en SQLite."""
    origin = normalize_prefix(prefix)

    result = MarketPriceExtraction([], Counter(), Counter(), Counter(), 0, {})
    seen: set[MarketPrice] = set()
    for row in rows:
        # 1. Unifica celdas vacías y marcadores de ausencia, sin imputarlos.
        values = {field: row[field] for field in INPUT_FIELDS}
        for field, value in values.items():
            if is_missing(value):
                result.missing[field] += 1
                values[field] = None

        # 2. Normaliza el período mensual sin inventar un día.
        year = normalize_year(values["year"])
        month = normalize_month(values["month"])

        # 3. Uniforma espacios, tildes y capitalización de los campos de texto.
        texts = {
            field: normalize_product(values[field]) if field == "prod_name"
            else normalize_text(values[field], uppercase=field in UPPERCASE_FIELDS)
            for field in TEXT_FIELDS
        }

        texts["packaging"] = normalize_packaging(texts["packaging"])

        # 4. Convierte cantidades y precios a números finitos con hasta tres decimales.
        numbers = {field: normalize_decimal(values[field]) for field in NUMERIC_FIELDS}

        # 5. Construye el objeto final y asigna el prefijo de la fuente.
        record = MarketPrice(
            id=None,
            year=year,
            month=month,
            prefix=origin,
            **texts,
            **numbers,
        )
        result.records.append(record)

        # 6. Resume conversiones inválidas, duplicados exactos y rangos numéricos.
        normalized = {"year": year, "month": month, **texts, **numbers}
        for field, value in normalized.items():
            if value is None and values[field] is not None:
                result.invalid[field] += 1
        if record in seen:
            result.duplicates += 1
        seen.add(record)
        for field, value in numbers.items():
            if value is None:
                continue
            if value <= 0:
                result.non_positive[field] += 1
            minimum, maximum = result.numeric_ranges.get(field, (value, value))
            result.numeric_ranges[field] = (min(minimum, value), max(maximum, value))

    return result
