"""Carga transaccional de los promedios mensuales del INEC."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import Row, connect

from .source_rows import normalized_rows

from ..domain.inec_monthly import monthly_prices
from .dimensions import read_market_price_dimensions
from .market_prices import sync_monthly_prices


def load_inec_monthly_prices(database: Path, source: str, catalog_year: int, canton_aliases: dict):
    with closing(connect(database, timeout=60)) as db, db:
        db.row_factory = Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("""
            SELECT t.*, r.file_id FROM tool_inec_prices t JOIN raw_records r ON r.record_id=t.raw_record_id
            JOIN raw_files f ON f.file_id=r.file_id WHERE f.source=? ORDER BY r.file_id,r.row_number
        """, (source,))
        prices, counts = monthly_prices(list(normalized_rows(rows)))
        dims = read_market_price_dimensions(database, prices, catalog_year=catalog_year,
                                            canton_aliases=canton_aliases, connection=db)
        sync_monthly_prices(db, prices, dims, "INEC_2014", counts)
    logging.getLogger(__name__).info("Domain INEC_2014 | %s", dict(counts))
    return counts
