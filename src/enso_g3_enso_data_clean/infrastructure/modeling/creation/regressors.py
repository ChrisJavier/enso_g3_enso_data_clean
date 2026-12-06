"""Adaptadores de Random Forest y XGBoost."""

from enso_g3_enso_data_clean.application.ports.forecasting import Regressor


def random_forest(seed: int, trees: int, *, max_depth=None, min_samples_leaf=1) -> Regressor:
    from sklearn.ensemble import RandomForestRegressor

    return RandomForestRegressor(n_estimators=trees, random_state=seed, n_jobs=1,
                                 max_depth=max_depth, min_samples_leaf=min_samples_leaf)


def xgboost(seed: int, trees: int, *, max_depth=None, learning_rate=None) -> Regressor:
    from xgboost import XGBRegressor

    return XGBRegressor(
        n_estimators=trees,
        max_depth=max_depth,
        learning_rate=learning_rate,
        objective="reg:squarederror",
        tree_method="hist",
        random_state=seed,
        n_jobs=1,
    )
