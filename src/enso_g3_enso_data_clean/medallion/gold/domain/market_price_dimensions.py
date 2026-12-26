"""Resolución de períodos y nombres oficiales para precios de mercados."""

from dataclasses import dataclass

from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import MarketPrice, normalize_text
from .markets import MARKETS, match_market


def geography_key(name: object) -> str | None:
    return normalize_text(name, uppercase=True)


@dataclass(frozen=True)
class MarketPriceFact:
    time_id: int | None
    market_type: str | None
    market_name: str | None
    prefix: str
    catalog_year: int | None
    province_code: str | None
    canton_code: str | None
    prod_name: str | None
    packaging: str | None
    quantity: float | None
    unit_of_measure: str | None
    avg_price_usd: float | None
    avg_price_usd_per_kg: float | None


@dataclass(frozen=True)
class MarketPriceDimensions:
    catalog_year: int
    periods: dict[tuple[int, int], int]
    provinces: dict[str | None, str]
    cantons: dict[tuple[str, str | None], str]

    def resolve(self, record: MarketPrice) -> MarketPriceFact:
        """Proyecta el precio con las claves disponibles de las dimensiones."""
        time_id = None
        if record.year is not None and record.month is not None:
            time_id = self.periods.get((record.year, record.month))
        province, canton = record.province, record.canton
        if match_market(record.market_name) == MARKETS["BOLIVAR-CARCHI"]:
            province, canton = "CARCHI", "BOLIVAR"
        province_code = self.provinces.get(geography_key(province))
        canton_code = None
        if province_code is not None:
            canton_code = self.cantons.get((province_code, geography_key(canton)))
        return MarketPriceFact(
            time_id=time_id,
            market_type=record.market_type,
            market_name=record.market_name,
            prefix=record.prefix,
            catalog_year=self.catalog_year if province_code is not None else None,
            province_code=province_code,
            canton_code=canton_code,
            prod_name=record.prod_name,
            packaging=record.packaging,
            quantity=record.quantity,
            unit_of_measure=record.unit_of_measure,
            avg_price_usd=record.avg_price_usd,
            avg_price_usd_per_kg=record.avg_price_usd_per_kg,
        )
