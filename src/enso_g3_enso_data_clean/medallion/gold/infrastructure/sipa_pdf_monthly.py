"""Sincronización de los precios mensuales provinciales del SIPA PDF."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import Row, connect

from .source_rows import normalized_rows
from .products import product_resolver
from .packaging import packaging_resolver

from ..domain.sipa_pdf_monthly import monthly_prices
from .dimensions import insert_time_months
from ..domain.market_prices import normalize_text


def load_pdf_monthly_prices(database: Path, catalog_year: int):
    with closing(connect(database, timeout=60)) as db, db:
        db.row_factory = Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        monthly, counts = monthly_prices(normalized_rows(db.execute("SELECT * FROM tool_sipa_pdf_prices")))
        provinces = {normalize_text(name, uppercase=True): code for name, code in db.execute(
            "SELECT province_name, province_code FROM dom_dim_province WHERE catalog_year=?", (catalog_year,)
        )}
        if monthly:
            months = [year * 12 + month - 1 for year, month, *_ in monthly]
            insert_time_months(db, min(months), max(months))
        periods = {(year, month): key for year, month, key in db.execute("SELECT year,month,time_id FROM dom_dim_time")}
        db.execute("""CREATE TEMP TABLE pdf_monthly (
            time_id INTEGER, province_code TEXT, product_id INTEGER, packaging_id INTEGER, price REAL,
            PRIMARY KEY(time_id,province_code,product_id,packaging_id))""")
        resolve = product_resolver(db)
        resolve_pack = packaging_resolver(db)
        for (year, month, province, product, package), price in monthly.items():
            if province not in provinces:
                raise ValueError(f"Provincia del boletín ausente en INEC {catalog_year}: {province}")
            db.execute("INSERT INTO pdf_monthly VALUES (?,?,?,?,?)",
                       (periods[year,month], provinces[province], resolve(product),
                        resolve_pack(package, prefix="SIPA_PDF"), float(price)))
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_dom_sipa_pdf_monthly
            ON dom_market_prices(time_id,province_code,product_id,packaging_id) WHERE prefix='SIPA_PDF'""")
        counts["insertados_o_actualizados"] = db.execute("""
            INSERT INTO dom_market_prices(time_id, province_code, product_id, packaging_id, avg_price_usd,
                                          catalog_year, market_type, prefix)
            SELECT time_id, province_code, product_id, packaging_id, price, ?, 'MAYORISTA', 'SIPA_PDF'
            FROM pdf_monthly WHERE TRUE
            ON CONFLICT(time_id,province_code,product_id,packaging_id) WHERE prefix='SIPA_PDF'
            DO UPDATE SET avg_price_usd=excluded.avg_price_usd, catalog_year=excluded.catalog_year
            WHERE dom_market_prices.avg_price_usd IS NOT excluded.avg_price_usd
               OR dom_market_prices.catalog_year IS NOT excluded.catalog_year
        """, (catalog_year,)).rowcount
        counts["retirados"] = db.execute("""
            DELETE FROM dom_market_prices AS d WHERE prefix='SIPA_PDF' AND NOT EXISTS (
                SELECT 1 FROM pdf_monthly AS p WHERE (p.time_id,p.province_code,p.product_id,p.packaging_id)
                                                = (d.time_id,d.province_code,d.product_id,d.packaging_id))
        """).rowcount
    logging.getLogger(__name__).info("Domain SIPA_PDF | %s", dict(counts))
    return counts
