"""Resolución transaccional de mercados en Domain."""

from functools import lru_cache

from ..domain.markets import match_market
from ..domain.market_prices import normalize_text


def market_resolver(db):
    """Resuelve una identidad por catálogo, provincia y nombre dentro de la transacción."""
    @lru_cache(maxsize=None)
    def resolve(name, year, province):
        key = normalize_text(name, uppercase=True)
        if not key:
            return None
        entry = match_market(key)
        if entry is None:
            raise ValueError(f"Mercado sin equivalencia en el catálogo: {name}")
        canonical, initials = entry
        db.execute("""INSERT INTO dom_dim_market(catalog_year,province_code,market_name,market_acronym)
                      VALUES (?,?,?,?) ON CONFLICT DO NOTHING""", (year, province, canonical, initials))
        return db.execute("""SELECT market_id FROM dom_dim_market WHERE catalog_year IS ?
                             AND province_code IS ? AND market_name=?""", (year, province, canonical)).fetchone()[0]
    return resolve
