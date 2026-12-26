"""Identificadores reproducibles de productos para las cargas de Oro."""

from functools import lru_cache
from hashlib import sha256

from ..domain.products import normalize_product


def product_resolver(db):
    @lru_cache(maxsize=None)
    def resolve(value):
        name = normalize_product(value)
        if name is None:
            return None
        # 48 bits caben sin pérdida en SQLite y en los números de JavaScript.
        product_id = int.from_bytes(sha256(name.encode("utf-8")).digest()[:6], "big")
        db.execute("""INSERT INTO dom_dim_product(product_id, prod_name) VALUES (?, ?)
                      ON CONFLICT(prod_name) DO NOTHING""", (product_id, name))
        return db.execute("SELECT product_id FROM dom_dim_product WHERE prod_name=?", (name,)).fetchone()[0]
    return resolve


def migrate_product_names(db, columns):
    if "time_id" not in columns or "prod_name" not in columns:
        return
    db.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
    db.execute("DROP INDEX IF EXISTS idx_dom_sipa_pdf_monthly")
    db.execute("ALTER TABLE dom_market_prices ADD COLUMN product_id INTEGER REFERENCES dom_dim_product(product_id)")
    resolve = product_resolver(db)
    names = db.execute("SELECT DISTINCT prod_name FROM dom_market_prices").fetchall()
    ids = {name: resolve(name) for name, in names}
    db.create_function("product_key", 1, ids.get)
    try:
        db.execute("UPDATE dom_market_prices SET product_id=product_key(prod_name)")
    finally:
        db.create_function("product_key", 1, None)
    db.execute("ALTER TABLE dom_market_prices DROP COLUMN prod_name")
