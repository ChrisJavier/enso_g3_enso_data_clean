import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from enso_g3_enso_data_clean.domain.forecasting import EnsoSeries, enso_as_of, month_position
from enso_g3_enso_data_clean.infrastructure.modeling.sqlite import SQLiteForecastData
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.noaa_enso import read_monthly
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import create_bronze_tables, insert_raw_file
from enso_g3_enso_data_clean.medallion.gold.domain.enso import normalize_monthly
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import create_domain_dimensions
from enso_g3_enso_data_clean.medallion.gold.infrastructure.enso import populate_monthly_enso
from enso_g3_enso_data_clean.medallion.silver.infrastructure.noaa_enso import load_monthly_tool


class MonthlyEnsoTests(unittest.TestCase):
    def test_two_anomalies_per_month_and_cutoff(self):
        with TemporaryDirectory() as folder:
            db = Path(folder) / "test.sqlite"
            file = db.with_name("sstoi.indices")
            file.write_text(
                "YR MON NINO1+2 ANOM NINO3 ANOM NINO4 ANOM NINO3.4 ANOM\n"
                "2023 12 25.1 -0.24 27 1 28 2 26.1 0.08\n"
                "2024 1 25.2 0.35 27 1 28 2 26.1 -0.12\n", encoding="ascii")
            create_bronze_tables(db)
            create_domain_dimensions(db)
            raw = read_monthly(file)
            names = ("NIÑO 1+2", "NIÑO 3.4")
            for added in (2, 0):
                self.assertEqual(insert_raw_file(db, raw), added)
                self.assertEqual(load_monthly_tool(db, raw.file_id), added)
                self.assertEqual(populate_monthly_enso(db, raw.file_id, source="NOAA CPC",
                                 series_version="test", names=names), 2 * added)
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("""
                    SELECT DISTINCT available_on FROM dom_dim_enso
                    WHERE availability_method='ESTIMATED_NEXT_MONTH_END' ORDER BY 1
                """).fetchall(), [("2024-01-31",), ("2024-02-29",)])
            for name, values in zip(names, ([-0.24, 0.35], [0.08, -0.12]), strict=True):
                obs = SQLiteForecastData(db).enso(EnsoSeries("NOAA CPC", name, name, "test"))
                self.assertEqual([o.anomaly for o in obs], values)
                self.assertEqual(enso_as_of(obs, month_position(202401)), (obs[0],))

    def test_invalid_months_and_missing_values(self):
        first = ("2024", "1", "0.1", "0.2")
        for row in (first, ("2024", "3", "0", "0"), ("2024", "2", "-99.99", "0"),
                    ("2024", "2", "0", "NaN"), ("2024", "13", "0", "0")):
            with self.subTest(row=row), self.assertRaises(ValueError):
                normalize_monthly([first, row])
