"""Dimensión de presentaciones y migración de precios históricos."""

from functools import lru_cache
from hashlib import sha256

from ..domain.packaging import UNSPECIFIED, normalize_packaging


def packaging_resolver(db):
    @lru_cache(maxsize=None)
    def resolve(value):
        label = normalize_packaging(value) or UNSPECIFIED
        key = int.from_bytes(sha256(label.encode("utf-8")).digest()[:6], "big")
        db.execute("""INSERT INTO dom_dim_packaging(packaging_id, packaging) VALUES (?, ?)
                      ON CONFLICT(packaging) DO NOTHING""", (key, label))
        return db.execute("SELECT packaging_id FROM dom_dim_packaging WHERE packaging=?", (label,)).fetchone()[0]
    return resolve


def migrate_packaging(db, columns):
    if not {"time_id", "packaging"} <= columns:
        return
    db.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
    db.execute("DROP INDEX IF EXISTS idx_dom_sipa_pdf_monthly")
    db.execute("ALTER TABLE dom_market_prices ADD COLUMN packaging_id INTEGER REFERENCES dom_dim_packaging(packaging_id)")
    resolve = packaging_resolver(db)
    for label, in db.execute("SELECT DISTINCT packaging FROM dom_market_prices").fetchall():
        db.execute("UPDATE dom_market_prices SET packaging_id=? WHERE packaging IS ?", (resolve(label), label))
    db.execute("ALTER TABLE dom_market_prices DROP COLUMN packaging")
