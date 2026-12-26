"""Recupera pesos después de cargar las cinco fuentes de precios en Oro."""

import logging
from collections import Counter, defaultdict
from contextlib import closing
from sqlite3 import Row, connect

from ..domain.packaging import UNSPECIFIED
from ..domain.weight_recovery import Reference, WeightPolicy, estimate
from .packaging import packaging_resolver


def _key(row):
    return tuple(row[k] for k in ("catalog_year", "province_code", "canton_code", "market_id",
                                  "product_id", "packaging", "unit_count"))


def recover_weights(database, policy=WeightPolicy()):
    counts = Counter()
    with closing(connect(database)) as db, db:
        db.row_factory = Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        # Recalcular desde la evidencia actual permite retirar inferencias obsoletas.
        db.execute("""UPDATE dom_market_prices SET packaging_id=source_packaging_id,
                      source_packaging_id=NULL, confidence_score=NULL, reference_count=NULL,
                      reference_last_month=NULL, reference_source=NULL WHERE source_packaging_id IS NOT NULL""")
        base = """SELECT p.*, d.packaging, d.unit_count, d.quantity, d.unit_of_measure,
                         d.weight_kg, d.conversion_method
                  FROM dom_market_prices p JOIN dom_dim_packaging d USING(packaging_id)"""
        pending = db.execute(base + " WHERE d.weight_kg IS NULL").fetchall()
        keys = {_key(row) for row in pending}
        history = defaultdict(list)
        for row in db.execute(base + """ WHERE d.conversion_method='DECLARED' AND d.is_approximate=0
                                        AND d.weight_kg>0 AND p.time_id IS NOT NULL"""):
            key = _key(row)
            if key in keys:
                history[key].append(Reference(row["time_id"], row["prefix"], row["weight_kg"],
                                              row["quantity"], row["unit_of_measure"]))
        resolve = packaging_resolver(db)
        for row in pending:
            key = _key(row)
            if (row["prefix"] == "INEC_2014" and row["unit_of_measure"] == "KG"
                    and row["packaging"] == UNSPECIFIED and row["avg_price_usd"] is None
                    and (row["avg_price_usd_per_kg"] or 0) > 0):
                method = "DIRECT_PRICE_PER_KG"
                target = resolve("VENTA POR PESO", 1, "KG", method=method)
                score, n, last, sources = None, 0, None, None
            else:
                match = None
                if (all(key[:5]) and row["time_id"] and row["packaging"] != UNSPECIFIED
                        and row["unit_count"] is None):
                    match = estimate(history[key], row["time_id"], row["prefix"], policy)
                if match is None:
                    counts[row["conversion_method"]] += 1
                    continue
                ref, method, score, n, last, sources = match
                target = resolve(row["packaging"], ref.quantity, ref.unit, method=method)
            db.execute("""UPDATE dom_market_prices SET source_packaging_id=packaging_id, packaging_id=?,
                          confidence_score=?, reference_count=?, reference_last_month=?, reference_source=?
                          WHERE id=?""", (target, score, n, last, sources, row["id"]))
            counts[method] += 1
    logging.getLogger(__name__).info("Domain | pesos revisados: %d | resultados: %s", len(pending), dict(counts))
    return counts
