"""Selección temporal de pesos declarados para una misma presentación y mercado."""

from collections import Counter
from dataclasses import dataclass
from statistics import fmean, median, pstdev


@dataclass(frozen=True)
class WeightPolicy:
    min_references: int = 10
    min_mode_share: float = 0.90
    max_cv: float = 0.05

    def __post_init__(self):
        if self.min_references < 1 or not 0.5 < self.min_mode_share <= 1 or not 0 <= self.max_cv < 1:
            raise ValueError("Umbrales de recuperación de pesos inválidos")


@dataclass(frozen=True)
class Reference:
    month: int
    source: str
    kg: float
    quantity: float
    unit: str


def estimate(references, month, source, policy):
    eligible = [r for r in references if r.month <= month]
    for local, method in ((True, "HISTORICAL_MATCH"), (False, "CROSS_SOURCE_MATCH")):
        sample = [r for r in eligible if (r.source == source) == local]
        if len(sample) < policy.min_references:
            continue
        weights = [r.kg for r in sample]
        mode, frequency = Counter(weights).most_common(1)[0]
        share = frequency / len(sample)
        if share < policy.min_mode_share or mode != median(weights) or pstdev(weights) / fmean(weights) > policy.max_cv:
            continue
        # Se conserva la cantidad declarada para no reconvertir kilos ya redondeados.
        selected = max((r for r in sample if r.kg == mode), key=lambda r: (r.month, r.source, r.unit, r.quantity))
        sources = ",".join(sorted({r.source for r in sample}))
        return selected, method, round(share, 3), len(sample), max(r.month for r in sample), sources
    return None
