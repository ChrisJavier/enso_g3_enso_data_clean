"""Adaptadores de Random Forest y XGBoost."""

from enso_g3_enso_data_clean.application.ports.forecasting import Regressor


def random_forest(seed: int, trees: int) -> Regressor:
    from sklearn.ensemble import RandomForestRegressor

    return RandomForestRegressor(n_estimators=trees, random_state=seed, n_jobs=1)


def xgboost(seed: int, trees: int) -> Regressor:
    from xgboost import XGBRegressor

    return XGBRegressor(
        n_estimators=trees,
        objective="reg:squarederror",
        tree_method="hist",
        random_state=seed,
        n_jobs=1,
    )
