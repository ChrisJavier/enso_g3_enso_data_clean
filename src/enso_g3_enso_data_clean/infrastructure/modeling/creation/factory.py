"""Ensamble de referencias y regresores configurados para el experimento."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import partial
from importlib.util import find_spec

from enso_g3_enso_data_clean.application.ports.forecasting import ForecastModel
from enso_g3_enso_data_clean.application.use_cases.modeling.training.tabular_forecast import (
    TabularForecaster,
)
from enso_g3_enso_data_clean.domain.forecast_features import FeatureSettings
from enso_g3_enso_data_clean.domain.forecasting import LastObservedPrice, SeasonalNaive
from enso_g3_enso_data_clean.infrastructure.modeling.creation.regressors import (
    random_forest,
    xgboost,
)

REFERENCES = {"last_observed": LastObservedPrice, "seasonal_naive": SeasonalNaive}
REGRESSORS = {
    "random_forest": ("sklearn", random_forest),
    "xgboost": ("xgboost", xgboost),
}


@dataclass(frozen=True)
class ModelDefinition:
    name: str
    algorithm: str
    seed: int | None = None
    trees: int | None = None

    @property
    def trainable(self) -> bool:
        return self.algorithm in REGRESSORS


def create_forecast_models(
    definitions: Sequence[ModelDefinition],
    features: FeatureSettings | None,
    climate_indices: tuple[str, ...],
) -> tuple[ForecastModel, ...]:
    if not definitions or len({item.name for item in definitions}) != len(definitions):
        raise ValueError("Configura al menos un modelo y usa nombres distintos en cada perfil.")

    models: list[ForecastModel] = []
    for include_enso in ((True, False) if climate_indices else (False,)):
        for item in definitions:
            reference = REFERENCES.get(item.algorithm)
            if reference is not None:
                if climate_indices:
                    raise ValueError(f"El modelo {item.name} no admite una comparación con ENSO.")
                models.append(reference(item.name))
                continue

            if not item.trainable:
                raise ValueError(f"Algoritmo no reconocido para el modelo {item.name}: {item.algorithm}.")
            if features is None or item.seed is None or item.trees is None or item.trees < 1:
                raise ValueError(f"Configura las variables, semilla y árboles para {item.name}.")
            package, builder = REGRESSORS[item.algorithm]
            if find_spec(package) is None:
                raise ValueError('Instala los modelos con python -m pip install -e ".[modeling]".')
            models.append(
                TabularForecaster(
                    f"{item.name}_{'con' if include_enso else 'sin'}_enso",
                    partial(builder, item.seed, item.trees),
                    features,
                    climate_indices,
                    include_enso,
                )
            )
    return tuple(models)
