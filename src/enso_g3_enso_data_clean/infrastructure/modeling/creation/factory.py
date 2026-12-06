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
    max_depth: int | None = None
    min_samples_leaf: int = 1
    learning_rate: float | None = None
    change_weight: float | None = None

    @property
    def trainable(self) -> bool:
        return self.algorithm in REGRESSORS

    @classmethod
    def from_config(cls, config, name):
        section = config[f"model:{name}"]
        return cls(
            name=name, algorithm=section["algorithm"],
            seed=section.getint("seed"), trees=section.getint("trees"),
            max_depth=section.getint("max_depth"),
            min_samples_leaf=section.getint("min_samples_leaf", fallback=1),
            learning_rate=section.getfloat("learning_rate"),
            change_weight=section.getfloat("change_weight"),
        )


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
            options = {"max_depth": item.max_depth}
            if item.algorithm == "random_forest":
                options["min_samples_leaf"] = item.min_samples_leaf
            else:
                options["learning_rate"] = item.learning_rate
            if item.change_weight is not None and (not 0 < item.change_weight <= 1 or 0 not in features.price_lags):
                raise ValueError("La corrección de precio requiere rezago 0 y un peso entre 0 (excluido) y 1.")
            if find_spec(package) is None:
                raise ValueError('Instala los modelos con python -m pip install -e ".[modeling]".')
            models.append(
                TabularForecaster(
                    f"{item.name}_{'con' if include_enso else 'sin'}_enso",
                    partial(builder, item.seed, item.trees, **options),
                    features,
                    climate_indices,
                    include_enso,
                    item.change_weight,
                )
            )
    return tuple(models)
