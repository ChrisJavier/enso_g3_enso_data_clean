"""Carga transaccional de los promedios mensuales del INEC."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import Row, connect

from ..domain.inec_monthly import monthly_prices
from .dimensions import read_market_price_dimensions
from .market_prices import COLUMNS_SQL, PRICE_VALUES, VALUES_SQL


def load_inec_monthly_prices(database: Path, source: str, catalog_year: int, canton_aliases: dict):
    with closing(connect(database, timeout=60)) as db, db:
        db.row_factory = Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("""
            SELECT t.*, r.file_id FROM tool_inec_prices t JOIN raw_records r ON r.record_id=t.raw_record_id
            JOIN raw_files f ON f.file_id=r.file_id WHERE f.source=? ORDER BY r.file_id,r.row_number
        """, (source,)).fetchall()
        prices, counts = monthly_prices(rows)
        dims = read_market_price_dimensions(database, prices, catalog_year=catalog_year,
                                            canton_aliases=canton_aliases, connection=db)
        stored = {}
        for row in db.execute(f"SELECT id,{COLUMNS_SQL} FROM dom_market_prices WHERE prefix='INEC_2014'"):
            stored[row[1:-2]] = (row[0], row[-2:])
        for price in prices:
            fact = dims.resolve(price)
            if (price.province and not fact.province_code) or (price.canton and not fact.canton_code):
                raise ValueError(f"Ubicación INEC sin correspondencia: {price.province}, {price.canton}")
            values = PRICE_VALUES(fact)
            previous = stored.pop(values[:-2], None)
            if previous is None:
                db.execute(f"INSERT INTO dom_market_prices ({COLUMNS_SQL}) VALUES ({VALUES_SQL})", values)
                counts["nuevos"] += 1
            elif previous[1] != values[-2:]:
                db.execute("UPDATE dom_market_prices SET avg_price_usd=?, avg_price_usd_per_kg=? WHERE id=?",
                           (*values[-2:], previous[0]))
                counts["actualizados"] += 1
        db.executemany("DELETE FROM dom_market_prices WHERE id=? AND prefix='INEC_2014'",
                       ((rid,) for rid, _ in stored.values()))
        counts["retirados"] = len(stored)
    logging.getLogger(__name__).info("Domain INEC_2014 | %s", dict(counts))
    return counts
