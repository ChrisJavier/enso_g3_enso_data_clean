"""Dimensión de presentaciones y migración de precios históricos."""

from functools import lru_cache
from hashlib import sha256

from ..domain.packaging import presentation


def create_packaging_dimension(db):
    db.execute("""CREATE TABLE IF NOT EXISTS dom_dim_packaging (
        packaging_id INTEGER PRIMARY KEY,
        packaging TEXT NOT NULL CHECK (length(trim(packaging)) > 0 AND packaging=upper(packaging)),
        quantity REAL CHECK (quantity > 0),
        unit_of_measure TEXT CHECK (unit_of_measure IN ('KG','LIBRA')),
        weight_kg REAL CHECK (weight_kg > 0),
        weight_lb REAL CHECK (weight_lb > 0),
        unit_count INTEGER CHECK (unit_count > 0),
        conversion_method TEXT NOT NULL,
        is_approximate INTEGER NOT NULL CHECK (is_approximate IN (0,1)),
        CHECK ((quantity IS NULL) = (weight_kg IS NULL)),
        CHECK ((quantity IS NULL) = (weight_lb IS NULL)),
        CHECK (quantity IS NULL OR unit_of_measure IS NOT NULL)
    )""")
    if "quantity" in {r[1] for r in db.execute("PRAGMA table_info(dom_dim_packaging)")}:
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_packaging_presentation
            ON dom_dim_packaging(packaging, IFNULL(quantity,0), IFNULL(unit_of_measure,''),
                                 IFNULL(unit_count,0), conversion_method, is_approximate)""")


def packaging_resolver(db):
    @lru_cache(maxsize=None)
    def resolve(value, quantity=None, unit=None, prefix=None, *, method=None):
        item = presentation(value, quantity, unit, prefix)
        if method is not None:
            item = item._replace(conversion_method=method, is_approximate=int(method != "DIRECT_PRICE_PER_KG"))
        key = int.from_bytes(sha256(repr(tuple(item)).encode("utf-8")).digest()[:6], "big")
        db.execute("""INSERT INTO dom_dim_packaging
                      (packaging_id, packaging, quantity, unit_of_measure, weight_kg, weight_lb,
                       unit_count, conversion_method, is_approximate)
                      VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(packaging_id) DO NOTHING""", (key, *item))
        stored = db.execute("SELECT * FROM dom_dim_packaging WHERE packaging_id=?", (key,)).fetchone()
        if tuple(stored)[1:] != item:
            raise ValueError(f"Colisión de identificador de presentación: {item}")
        return key
    return resolve


def migrate_packaging(db, columns):
    old_dim = "quantity" not in {r[1] for r in db.execute("PRAGMA table_info(dom_dim_packaging)")}
    if not old_dim and "packaging" not in columns:
        return
    db.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
    db.execute("DROP INDEX IF EXISTS idx_dom_sipa_pdf_monthly")
    if old_dim:
        db.execute("ALTER TABLE dom_dim_packaging RENAME TO packaging_legacy")
        create_packaging_dimension(db)
    if "packaging_id" in columns:
        db.execute("ALTER TABLE dom_market_prices ADD COLUMN packaging TEXT")
        db.execute("""UPDATE dom_market_prices SET packaging=(
            SELECT packaging FROM packaging_legacy WHERE packaging_id=dom_market_prices.packaging_id)""")
        db.execute("ALTER TABLE dom_market_prices DROP COLUMN packaging_id")
    if old_dim:
        db.execute("DROP TABLE packaging_legacy")
    if not columns:
        return
    db.execute("ALTER TABLE dom_market_prices ADD COLUMN packaging_id INTEGER REFERENCES dom_dim_packaging(packaging_id)")
    resolve = packaging_resolver(db)
    fields = ["packaging"] + [n if n in columns else "NULL" for n in ("quantity", "unit_of_measure", "prefix")]
    combinations = db.execute(f"SELECT DISTINCT {','.join(fields)} FROM dom_market_prices").fetchall()
    ids = {tuple(row): resolve(*row) for row in combinations}
    db.create_function("presentation_key", 4, lambda *args: ids[args])
    try:
        db.execute(f"UPDATE dom_market_prices SET packaging_id=presentation_key({','.join(fields)})")
    finally:
        db.create_function("presentation_key", 4, None)
    for name in ("packaging", "quantity", "unit_of_measure"):
        if name == "packaging" or name in columns:
            db.execute(f"ALTER TABLE dom_market_prices DROP COLUMN {name}")
