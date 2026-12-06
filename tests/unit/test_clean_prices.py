"""Pruebas del consenso entre registros de mercado."""

import unittest

try:
    import pandas as pd
except ModuleNotFoundError:
    pd = None


@unittest.skipIf(pd is None, "Requiere el extra analysis")
class CleaningTest(unittest.TestCase):
    def test_outlier_bounds_use_only_prior_distinct_months_in_each_series(self):
        from enso_g3_enso_data_clean.domain.modeling.preprocessing.outliers.market_prices import (
            SERIES_FIELDS, TARGET, validate_price_outliers,
        )

        base = dict.fromkeys(SERIES_FIELDS, "serie")
        rows = [dict(base, time_id=202500 + month, id=i, **{TARGET: price})
                for i, (month, price) in enumerate([(1, 1), (2, 2), (2, 2), (3, 3),
                                                     (4, 4), (5, 20), (7, 500)])]
        rows.append(dict(rows[4], id=7, market_name="otro", **{TARGET: 500}))
        flagged, report = validate_price_outliers(pd.DataFrame(rows[::-1]), 4, 4, 1.5)
        self.assertEqual(flagged.id.tolist(), [5])
        self.assertEqual(flagged.limite_superior.item(), 5.5)
        self.assertEqual(report["sin_evaluar"], 7)

    def test_model_columns_keep_publication_control_only_for_climate(self):
        from enso_g3_enso_data_clean.domain.modeling.preprocessing.cleaning.model_columns import (
            validate_model_columns,
        )

        frame = pd.DataFrame({"time_id": [202501], "enso_available_on": [None], "extra": [1]})
        prices = validate_model_columns(frame, with_enso=False)
        climate = validate_model_columns(frame, with_enso=True)
        self.assertIn("enso_available_on", prices["excluidas"])
        self.assertEqual(climate["requeridas_sin_datos"], ["enso_available_on"])
        self.assertIn("avg_price_usd_per_kg", climate["ausentes"])
        self.assertEqual(prices["columnas"]["extra"]["uso"], "revisar")

    def test_canton_requires_unique_compatible_evidence(self):
        from enso_g3_enso_data_clean.domain.modeling.preprocessing.cleaning.market_prices import (
            FIELDS, clean_prices,
        )

        row = dict.fromkeys(FIELDS)
        row.update(prefix="SIPA", market_type="MAYORISTA", market_name="QUITO",
                   catalog_year=2025, province_code="17", province="PICHINCHA",
                   canton_code="1701", canton="QUITO", time_id=202501)
        rows = [row, row, dict(row, canton=" S/D ", market_name=" quito "),
                dict(row, canton=None, province="OTRA"), dict(row, market_name="OTRO"),
                dict(row, market_name="OTRO", canton="SEGUNDO", canton_code="1702"),
                dict(row, market_name="OTRO", canton=None, canton_code=None)]
        frame = pd.DataFrame(rows).assign(id=range(1, 8))
        cleaned, report = clean_prices(frame)
        self.assertEqual(cleaned.loc[2, "canton"], "QUITO")
        self.assertTrue(cleaned.loc[[3, 6], "canton"].isna().all())
        self.assertEqual(report["columnas"]["canton"]["imputados"], 1)
        self.assertEqual(report["columnas"]["canton"]["faltantes_con_patron_ambiguo"], 1)
        self.assertEqual(report["detalle_imputaciones"][0]["registros_de_apoyo"], 2)
