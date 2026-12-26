"""Concilia cotizaciones mensuales PDF con las del Excel en USD por presentación."""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from configparser import ConfigParser
from contextlib import closing
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from sqlite3 import Row, connect

from enso_g3_enso_data_clean.medallion.gold.domain.products import normalize_product
from enso_g3_enso_data_clean.medallion.gold.domain.packaging import normalize_packaging
from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import (
    normalize_month, normalize_text, normalize_year,
)

def positive_decimal(value):
    try:
        amount = Decimal(str(value).strip().replace(",", "."))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and amount > 0 else None


def presentation(row):
    label = normalize_packaging(row["packaging"])
    if row["prefix"] == "SIPA_PDF":
        if "quantity" in row.keys() and row["quantity"] is not None:
            return (label, positive_decimal(row["quantity"]), row["unit_of_measure"])
        if label == "QUINTAL":
            return ("QUINTAL", Decimal(100), "LIBRA")
        match = re.fullmatch(r"(\w+) APROX\. (\d+(?:\.\d+)?) LB", label or "")
        return (match[1], Decimal(match[2]), "LIBRA") if match else None
    weight = positive_decimal(row["quantity"])
    if label and weight is not None and row["unit_of_measure"]:
        return (label, weight,
                normalize_text(row["unit_of_measure"], uppercase=True))
    return None


def comparison(price, candidates):
    if not candidates:
        return "sin_contraparte"
    amounts = {positive_decimal(row["avg_price_usd"]) for row in candidates} - {None}
    if price is None or not amounts:
        return "sin_precio_comparable"
    if price in amounts:
        return "exacto"
    cent = Decimal("0.01")
    rounded = price.quantize(cent, rounding=ROUND_HALF_UP)
    if any(value.quantize(cent, rounding=ROUND_HALF_UP) == rounded for value in amounts):
        return "solo_al_centavo"
    return "diferente"


def compare(db):
    excel = defaultdict(list)
    for row in db.execute("""
        SELECT raw_record_id AS id, 'SIPA' AS prefix, year, month, province, market_type,
               market AS market_name, product, packaging, quantity, unit_of_measure, avg_price_usd
        FROM tool_sipa_prices ORDER BY raw_record_id
    """):
        year, month = normalize_year(row["year"]), normalize_month(row["month"])
        product = normalize_product(row["product"])
        key = (year * 100 + month if year and month else None, normalize_text(row["province"], uppercase=True),
               product, presentation(row))
        if all(key):
            excel[key].append(row)

    for row in db.execute("""
        SELECT *
        FROM dom_market_prices_detail WHERE prefix='SIPA_PDF'
        ORDER BY time_id, province, prod_name, packaging, id
    """):
        key = row["time_id"], normalize_text(row["province"], uppercase=True), normalize_product(row["prod_name"]), presentation(row)
        candidates = excel.get(key, [])
        price = positive_decimal(row["avg_price_usd"])
        wholesale = [r for r in candidates if normalize_text(r["market_type"], uppercase=True) == "MAYORISTA"]
        details = [dict(id=r["id"], mercado=r["market_name"], tipo=r["market_type"], usd=r["avg_price_usd"])
                   for r in candidates]
        yield dict(id_pdf=row["id"], periodo=row["time_id"], provincia=row["province"], producto=row["prod_name"],
                   presentacion_pdf=row["packaging"], usd_pdf=price, candidatos_excel=len(candidates),
                   comparacion=comparison(price, candidates), comparacion_mayorista=comparison(price, wholesale),
                   detalle_excel=json.dumps(details, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/modeling/evaluation/conciliacion_pdf_excel.csv"))
    args = parser.parse_args()
    config = ConfigParser(interpolation=None)
    config.read("config/modeling.ini", encoding="utf-8")
    database = args.database or Path(config["sqlite"]["path"])
    with closing(connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = Row
        db.execute("BEGIN")
        results = list(compare(db))
    if not results:
        parser.exit(1, "Domain no contiene cotizaciones del SIPA_PDF.\n")
    args.output.parent.mkdir(exist_ok=True, parents=True)
    with args.output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=results[0])
        writer.writeheader()
        writer.writerows(results)
    for field in ("comparacion", "comparacion_mayorista"):
        print(field, dict(Counter(row[field] for row in results)))
    print(args.output)


if __name__ == "__main__":
    main()
