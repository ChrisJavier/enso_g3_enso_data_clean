"""Esquema SQLite de precios de mercados en la capa Domain."""

from collections import Counter
from collections.abc import Iterable
from contextlib import closing
from dataclasses import fields, replace
from pathlib import Path
from sqlite3 import Connection, Row, connect

from .source_rows import normalized_rows
from .markets import market_resolver
from .packaging import migrate_packaging, packaging_resolver
from .products import migrate_product_names, product_resolver

from enso_g3_enso_data_clean.medallion.gold.application.market_prices import (
    MarketPriceExtraction,
    normalize_market_prices,
)
from enso_g3_enso_data_clean.medallion.gold.domain.market_price_dimensions import (
    MarketPriceDimensions,
    MarketPriceFact,
)
from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import MarketPrice, normalize_prefix

PRICE_COLUMNS = tuple(field.name for field in fields(MarketPriceFact)
                      if field.name not in {"quantity", "unit_of_measure"})
STORAGE_NAMES = {"market_name": "market_id", "prod_name": "product_id", "packaging": "packaging_id"}
COLUMNS_SQL = ", ".join(STORAGE_NAMES.get(name, name) for name in PRICE_COLUMNS)
# La sincronización compara la presentación de origen, incluso tras una imputación.
SOURCE_COLUMNS_SQL = COLUMNS_SQL.replace("packaging_id", "COALESCE(source_packaging_id, packaging_id)")
VALUES_SQL = ", ".join("?" for _ in PRICE_COLUMNS)


def price_encoder(db):
    market = market_resolver(db)
    product = product_resolver(db)
    packaging = packaging_resolver(db)

    def encode(fact):
        values = vars(fact).copy()
        values["market_name"] = market(fact.market_name, fact.catalog_year, fact.province_code)
        values["prod_name"] = product(fact.prod_name)
        values["packaging"] = packaging(fact.packaging, fact.quantity, fact.unit_of_measure, fact.prefix)
        return tuple(values[field] for field in PRICE_COLUMNS)
    return encode


def migrate_market_names(db, columns):
    if "time_id" not in columns or "market_name" not in columns:
        return
    db.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
    db.execute("ALTER TABLE dom_market_prices ADD COLUMN market_id INTEGER REFERENCES dom_dim_market(market_id)")
    resolve = market_resolver(db)
    for name, year, province in db.execute(
        "SELECT DISTINCT market_name,catalog_year,province_code FROM dom_market_prices WHERE market_name IS NOT NULL"
    ).fetchall():
        db.execute("""UPDATE dom_market_prices SET market_id=?
                      WHERE market_name=? AND catalog_year IS ? AND province_code IS ?""",
                   (resolve(name, year, province), name, year, province))
    db.execute("ALTER TABLE dom_market_prices DROP COLUMN market_name")


def extract_market_prices(
    database: Path, source_table: str, *, prefix: str
) -> MarketPriceExtraction:
    """Extrae una tabla Tool de precios y normaliza sus filas en memoria."""
    uri = f"{database.resolve().as_uri()}?mode=ro"
    with closing(connect(uri, uri=True)) as connection:
        connection.row_factory = Row
        source = connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?",
            (source_table,),
        ).fetchone()
        if source is None:
            raise ValueError(f"No existe la tabla Tool {source_table}.")
        quoted_table = '"' + source_table.replace('"', '""') + '"'
        rows = connection.execute(
            f"""
            SELECT year, month, market_type, market AS market_name, province, canton,
                   product AS prod_name, packaging, quantity, unit_of_measure,
                   avg_price_usd, avg_price_usd_per_kg
            FROM {quoted_table}
            """
        )
        return normalize_market_prices(normalized_rows(rows), prefix=prefix)


def create_market_prices_table(database: Path) -> None:
    """Crea el esquema con claves foráneas en una base nueva."""
    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        columns = {row[1] for row in connection.execute("PRAGMA table_info(dom_market_prices)")}
        if not columns or "time_id" in columns:
            migrate_market_names(connection, columns)
            migrate_product_names(connection, columns)
            migrate_packaging(connection, columns)
            _create_market_prices_schema(connection)


RECOVERY_COLUMNS = {
    "source_packaging_id": "INTEGER REFERENCES dom_dim_packaging(packaging_id)",
    "confidence_score": "REAL CHECK (confidence_score BETWEEN 0 AND 1)",
    "reference_count": "INTEGER CHECK (reference_count >= 0)",
    "reference_last_month": "INTEGER",
    "reference_source": "TEXT",
}


def _create_market_prices_schema(connection: Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS dom_market_prices (
            id INTEGER PRIMARY KEY,
            time_id INTEGER REFERENCES dom_dim_time(time_id),
            market_type TEXT,
            market_id INTEGER REFERENCES dom_dim_market(market_id),
            prefix TEXT NOT NULL,
            catalog_year INTEGER,
            province_code TEXT,
            canton_code TEXT,
            product_id INTEGER REFERENCES dom_dim_product(product_id),
            packaging_id INTEGER NOT NULL REFERENCES dom_dim_packaging(packaging_id),
            avg_price_usd REAL,
            avg_price_usd_per_kg REAL,
            FOREIGN KEY (catalog_year, province_code)
                REFERENCES dom_dim_province(catalog_year, province_code),
            FOREIGN KEY (catalog_year, province_code, canton_code)
                REFERENCES dom_dim_canton(catalog_year, province_code, canton_code),
            CHECK ((catalog_year IS NULL) = (province_code IS NULL)),
            CHECK (canton_code IS NULL OR province_code IS NOT NULL)
        )
        """
    )
    columns = {row[1] for row in connection.execute("PRAGMA table_info(dom_market_prices)")}
    if not RECOVERY_COLUMNS.keys() <= columns:
        connection.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
        for name, definition in RECOVERY_COLUMNS.items():
            if name not in columns:
                connection.execute(f"ALTER TABLE dom_market_prices ADD COLUMN {name} {definition}")
    connection.execute(
        """
        CREATE VIEW IF NOT EXISTS dom_market_prices_detail AS
        SELECT prices.id, time.year, time.month, prices.market_type, market.market_name,
               prices.prefix, province.province_name AS province, canton.canton_name AS canton,
               product.prod_name, pack.packaging, pack.quantity, pack.unit_of_measure,
               prices.avg_price_usd, prices.avg_price_usd_per_kg,
               prices.time_id, prices.catalog_year, prices.province_code, prices.canton_code, prices.market_id,
               prices.product_id, prices.packaging_id, pack.weight_kg, pack.weight_lb,
               pack.unit_count, pack.conversion_method, pack.is_approximate,
               prices.source_packaging_id, prices.confidence_score, prices.reference_count,
               prices.reference_last_month, prices.reference_source
        FROM dom_market_prices AS prices
        LEFT JOIN dom_dim_packaging AS pack USING (packaging_id)
        LEFT JOIN dom_dim_product AS product USING (product_id)
        LEFT JOIN dom_dim_market AS market USING (market_id)
        LEFT JOIN dom_dim_time AS time USING (time_id)
        LEFT JOIN dom_dim_province AS province
             ON province.catalog_year = prices.catalog_year
            AND province.province_code = prices.province_code
        LEFT JOIN dom_dim_canton AS canton
             ON canton.catalog_year = prices.catalog_year
            AND canton.province_code = prices.province_code
            AND canton.canton_code = prices.canton_code
        """
    )


def _migrate_market_prices_schema(
    connection: Connection, dimensions: MarketPriceDimensions
) -> None:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(dom_market_prices)")}
    if not columns.intersection({"year", "source_province", "source_canton"}):
        return
    expected_count = connection.execute("SELECT COUNT(*) FROM dom_market_prices").fetchone()[0]
    connection.execute("DROP VIEW IF EXISTS dom_market_prices_detail")
    connection.execute("ALTER TABLE dom_market_prices RENAME TO dom_market_prices_legacy")
    _create_market_prices_schema(connection)
    if "year" in columns:
        inserted = _copy_legacy_prices(connection, dimensions)
    else:
        inserted = connection.execute(
            f"""
            INSERT INTO dom_market_prices (id, {COLUMNS_SQL})
            SELECT id, {COLUMNS_SQL} FROM dom_market_prices_legacy
            """
        ).rowcount
    if inserted != expected_count:
        raise RuntimeError("La migración no conservó todos los precios de mercados.")
    if connection.execute("PRAGMA foreign_key_check(dom_market_prices)").fetchone():
        raise RuntimeError("La migración produjo referencias inválidas en precios de mercados.")
    connection.execute("DROP TABLE dom_market_prices_legacy")


def _copy_legacy_prices(connection: Connection, dimensions: MarketPriceDimensions) -> int:
    original = connection.execute(
        """
        SELECT id, year, month, market_type, market_name, prefix, province, canton,
               prod_name, packaging, quantity, unit_of_measure, avg_price_usd,
               avg_price_usd_per_kg
        FROM dom_market_prices_legacy
        """
    )
    encode = price_encoder(connection)
    migrated = []
    for row in original:
        price = MarketPrice(*row)
        price = replace(price, prefix=normalize_prefix(price.prefix))
        fact = dimensions.resolve(price)
        if fact.time_id is None and (price.year is not None or price.month is not None):
            raise ValueError(f"No se pudo migrar el período del precio {price.id}.")
        migrated.append((price.id, *encode(fact)))
    cursor = connection.executemany(
        f"INSERT INTO dom_market_prices (id, {COLUMNS_SQL}) VALUES (?, {VALUES_SQL})",
        migrated,
    )
    return cursor.rowcount


def insert_market_prices(
    database: Path,
    records: Iterable[MarketPriceFact],
    *,
    prefix: str,
    dimensions: MarketPriceDimensions,
) -> int:
    """Inserta las ocurrencias nuevas de una fuente en una sola transacción."""
    prefix = normalize_prefix(prefix)
    with closing(connect(database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        _migrate_market_prices_schema(connection, dimensions)
        encode = price_encoder(connection)
        incoming: Counter[tuple[object, ...]] = Counter()
        for record in records:
            if record.prefix != prefix:
                raise ValueError("Los registros de Domain deben pertenecer a la fuente indicada.")
            incoming[encode(record)] += 1
        existing = Counter(
            connection.execute(
                f"SELECT {SOURCE_COLUMNS_SQL} FROM dom_market_prices WHERE prefix = ?",
                (prefix,),
            )
        )
        new_rows = incoming - existing
        cursor = connection.executemany(
            f"INSERT INTO dom_market_prices ({COLUMNS_SQL}) VALUES ({VALUES_SQL})",
            new_rows.elements(),
        )
        return cursor.rowcount


def sync_monthly_prices(db, prices, dims, prefix, counts):
    """Sincroniza las series mensuales de una fuente dentro de su transacción."""
    encode = price_encoder(db)
    stored = {}
    # Dos grafías históricas pueden compartir ahora la misma clave mensual.
    for row in db.execute(f"SELECT id,{SOURCE_COLUMNS_SQL} FROM dom_market_prices WHERE prefix=? ORDER BY id DESC", (prefix,)):
        stored.setdefault(row[1:-2], []).append((row[0], row[-2:]))
    for price in prices:
        if price.prefix != prefix:
            raise ValueError("Fuente inesperada en el promedio mensual.")
        fact = dims.resolve(price)
        if (price.province and not fact.province_code) or (price.canton and not fact.canton_code):
            raise ValueError(f"Ubicación INEC sin correspondencia: {price.province}, {price.canton}")
        values = encode(fact)
        matches = stored.get(values[:-2])
        if not matches:
            db.execute(f"INSERT INTO dom_market_prices ({COLUMNS_SQL}) VALUES ({VALUES_SQL})", values)
            counts["nuevos"] += 1
            continue
        previous_id, previous_prices = matches.pop()
        if previous_prices != values[-2:]:
            db.execute("UPDATE dom_market_prices SET avg_price_usd=?, avg_price_usd_per_kg=? WHERE id=?",
                       (*values[-2:], previous_id))
            counts["actualizados"] += 1
    counts["retirados"] = db.executemany(
        "DELETE FROM dom_market_prices WHERE id=? AND prefix=?",
        ((rid, prefix) for matches in stored.values() for rid, _ in matches),
    ).rowcount
