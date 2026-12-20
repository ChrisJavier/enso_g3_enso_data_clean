"""Carga mensual del Mercado Mayorista de Ambato en la tabla común de Oro."""

import logging
from contextlib import closing
from pathlib import Path
from sqlite3 import Row, connect

from .source_rows import normalized_rows

from ..domain.ambato_monthly import monthly_prices
from ..domain.market_prices import normalize_text
from .dimensions import read_market_price_dimensions
from .market_prices import sync_monthly_prices


def load_ambato_monthly_prices(database: Path, settings, catalog_year: int):
    location = [normalize_text(settings[key], uppercase=True) for key in ("market", "province", "canton")]
    if not all(location):
        raise ValueError("Falta mercado, provincia o cantón en la configuración de Ambato.")
    with closing(connect(database, timeout=60)) as db, db:
        db.row_factory = Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        prices, counts = monthly_prices(normalized_rows(db.execute("SELECT * FROM tool_mmamb_prices")), *location)
        dims = read_market_price_dimensions(database, prices, catalog_year=catalog_year,
                                            canton_aliases={}, connection=db)
        sync_monthly_prices(db, prices, dims, "MMAMB", counts)
    logging.getLogger(__name__).info("Domain MMAMB | %s", dict(counts))
    return counts
