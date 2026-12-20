"""Publicación mensual de precios de Quito en la tabla común de Domain."""

import logging
from contextlib import closing
from sqlite3 import Row, connect

from .source_rows import normalized_rows

from ..domain.ambato_monthly import monthly_prices
from ..domain.market_prices import normalize_text
from ..domain.quito_monthly import observations
from .dimensions import read_market_price_dimensions
from .market_prices import sync_monthly_prices


def load_quito_monthly_prices(database, settings, catalog_year, canton_aliases):
    location = [normalize_text(settings[key], uppercase=True) for key in ("market", "province", "canton")]
    if not all(location):
        raise ValueError("Falta mercado, provincia o cantón en la configuración de Quito.")
    with closing(connect(database, timeout=60)) as db, db:
        db.row_factory = Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        rows = observations(normalized_rows(db.execute("SELECT * FROM tool_mmdmq_prices")))
        prices, counts = monthly_prices(rows, *location, prefix="MMDMQ")
        dims = read_market_price_dimensions(database, prices, catalog_year=catalog_year,
                                            canton_aliases=canton_aliases, connection=db)
        sync_monthly_prices(db, prices, dims, "MMDMQ", counts)
    logging.getLogger(__name__).info("Domain MMDMQ | %s", dict(counts))
    return counts
