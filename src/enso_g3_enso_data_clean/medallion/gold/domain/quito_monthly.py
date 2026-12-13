"""Fechas de observación y nombres comerciales de los boletines de Quito."""

import re
from datetime import date

from .market_prices import normalize_text

MONTHS = "ENERO FEBRERO MARZO ABRIL MAYO JUNIO JULIO AGOSTO SEPTIEMBRE OCTUBRE NOVIEMBRE DICIEMBRE".split()


def bulletin_date(row):
    name = (row["original_name"] or "").upper()
    numeric = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b", name)
    written = re.search(r"\b(\d{1,2}) DE ([A-Z]+) (?:DE )?(\d{4})\b", name)
    try:
        from_name = None
        if numeric:
            day, month, year = map(int, numeric.groups())
            from_name = date(year, month, day)
        elif written:
            day, month, year = written.groups()
            from_name = date(int(year), MONTHS.index(month) + 1, int(day))
        observed = from_name
        if row["printed_date"]:
            day, month, year = map(int, row["printed_date"].split("/"))
            observed = date(year, month, day)
            if from_name and from_name != observed:
                return None
        if observed and (observed.year, observed.month) == (int(row["folder_year"]), int(row["folder_month"])):
            return observed.isoformat()
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def commercial_name(row):
    name = normalize_text(row["product"], uppercase=True)
    if not name:
        return None
    for key in ("variety", "grade"):
        detail = normalize_text(row[key], uppercase=True)
        if detail and f" {detail} " not in f" {name} ":
            name += " " + detail
    return name


def observations(rows):
    for row in rows:
        yield dict(register_date=bulletin_date(row), product=commercial_name(row),
                   packaging=row["packaging"], weight_kg=row["weight_kg"],
                   price=(row["price"] or "").strip().removeprefix("$").strip(),
                   extraction_status=row["extraction_status"])
