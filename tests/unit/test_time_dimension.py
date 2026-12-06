import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import (
    create_domain_dimensions, populate_time_dimension,
)


class TimeDimensionTests(unittest.TestCase):
    def test_horizon_advances_only_when_a_new_price_arrives(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "calendar.sqlite"
            create_domain_dimensions(path)
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE dom_market_prices_detail "
                           "(year, month, avg_price_usd, avg_price_usd_per_kg)")
                self.assertEqual(populate_time_dimension(path), 0)
                db.execute("INSERT INTO dom_market_prices_detail VALUES (2026, 12, 2, 1)")
                db.commit()
                self.assertEqual(populate_time_dimension(path), 241)
                self.assertEqual(populate_time_dimension(path), 0)
                db.execute("INSERT INTO dom_market_prices_detail VALUES (2027, 1, 2, 1)")
                db.commit()
                self.assertEqual(populate_time_dimension(path), 1)
                self.assertEqual(db.execute("SELECT max(time_id) FROM dom_dim_time").fetchone(), (204701,))
