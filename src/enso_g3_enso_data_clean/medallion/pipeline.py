"""Punto de entrada y orquestador del pipeline."""

import logging
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from configparser import ConfigParser
from functools import partial
from pathlib import Path

from enso_g3_enso_data_clean.medallion.gold.domain.market_prices import normalize_prefix
from enso_g3_enso_data_clean.medallion.gold.infrastructure.dimensions import (
    create_domain_dimensions,
    populate_time_dimension,
    read_market_price_dimensions,
)
from enso_g3_enso_data_clean.medallion.gold.infrastructure.enso import populate_enso_dimension
from enso_g3_enso_data_clean.medallion.gold.infrastructure.inec_geography import (
    populate_geography_dimensions,
)
from enso_g3_enso_data_clean.medallion.gold.infrastructure.market_prices import (
    create_market_prices_table,
    extract_market_prices,
    insert_market_prices,
)
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.inec_geography import (
    download_geography_catalog,
    read_geography_catalog,
)
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.noaa_enso import download_roni, read_roni
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa import (
    download_sipa_prices,
    extract_sipa_prices,
)
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sqlite import (
    create_bronze_tables,
    insert_raw_file,
)
from enso_g3_enso_data_clean.medallion.silver.infrastructure.inec_geography import (
    load_inec_geography_tool,
)
from enso_g3_enso_data_clean.medallion.silver.infrastructure.noaa_enso import load_roni_tool
from enso_g3_enso_data_clean.medallion.silver.infrastructure.sipa import (
    create_sipa_tool_table,
    load_sipa_tool,
)

PipelineStep = Callable[[], None]
LOGGER = logging.getLogger(__name__)


def run_pipeline(steps: Sequence[PipelineStep]) -> None:
    """Ejecuta los pasos del pipeline en el orden indicado."""
    for step in steps:
        step()


def load_sipa_bronze(
    source: Path,
    output_dir: Path,
    database: Path,
    *,
    header_row: int,
    price_sheets: Mapping[str, str],
) -> None:
    """Lee el Excel, exporta los CSV y carga los registros en Bronce."""
    raw_file = extract_sipa_prices(
        source, output_dir, header_row=header_row, price_sheets=price_sheets
    )
    inserted = insert_raw_file(database, raw_file)
    print(f"Bronce SQLite ({database}): {inserted} registros nuevos.")


def populate_sipa_tool(database: Path, price_sheets: Mapping[str, str]) -> None:
    """Carga en Tool los registros de mercados del SIPA disponibles en Bronce."""
    inserted = load_sipa_tool(database, price_sheets)
    print(f"Tool SQLite ({database}): {inserted} registros nuevos.")


def populate_market_prices(database: Path, source_table: str, prefix: str) -> None:
    """Normaliza, inserta y registra el resultado de la carga en Domain."""
    prefix = normalize_prefix(prefix)
    result = extract_market_prices(database, source_table, prefix=prefix)
    geography = read_inec_geography_config()
    catalog_year = geography.getint("inec_geography", "catalog_year")
    dimensions = read_market_price_dimensions(
        database,
        result.records,
        catalog_year=catalog_year,
        canton_aliases=dict(geography.items("canton_aliases")),
    )
    records = []
    unmatched = Counter()
    nulls = result.missing + result.invalid
    missing_periods = 0
    for record in result.records:
        adjusted = dimensions.resolve(record)
        records.append(adjusted)
        if adjusted.time_id is None:
            missing_periods += 1
            if record.year is not None:
                nulls["year"] += 1
            if record.month is not None:
                nulls["month"] += 1
        if adjusted.canton_code is None:
            unmatched[(record.province, record.canton)] += 1
    inserted = insert_market_prices(database, records, prefix=prefix, dimensions=dimensions)
    total_duplicates = len(records) - len(set(records))
    LOGGER.info(
        "Domain | fuente: %s | tabla de origen: %s | registros totales: %d "
        "| registros insertados: %d | total_duplicados: %d | nulos: %d "
        "| formato de fecha: YYYY-MM (referencia a dom_dim_time)",
        prefix, source_table, len(records), inserted, total_duplicates,
        sum(nulls.values()),
    )
    LOGGER.info(
        "Domain | nulos por campo: %s | conversiones inválidas: %s "
        "| valores no positivos: %s | rangos numéricos (mín., máx.): %s",
        dict(nulls), dict(result.invalid), dict(result.non_positive), result.numeric_ranges,
    )
    LOGGER.info(
        "Domain | catálogo INEC: %d | períodos sin correspondencia: %d "
        "| registros sin geografía INEC: %d | ubicaciones de origen: %s",
        catalog_year, missing_periods, sum(unmatched.values()), dict(unmatched),
    )


def populate_domain_time(database: Path, forecast_years: int = 20) -> None:
    inserted = populate_time_dimension(database, forecast_years)
    LOGGER.info("Domain | dimensión de tiempo | meses insertados: %d | años futuros: %d",
                inserted, forecast_years)


def read_inec_geography_config() -> ConfigParser:
    config = ConfigParser(interpolation=None)
    config.optionxform = str
    with Path("config/inec_geography.ini").open(encoding="utf-8") as config_file:
        config.read_file(config_file)
    return config


def populate_inec_geography(database: Path) -> None:
    settings = read_inec_geography_config()["inec_geography"]
    archive = Path(settings["archive"])
    catalog_year = settings.getint("catalog_year")
    snapshot = settings.get("snapshot", "").strip()
    download_geography_catalog(
        settings["url"],
        archive,
        settings["workbook"],
        snapshot=Path(snapshot) if snapshot else None,
        expected_sha256=settings.get("sha256"),
    )
    raw_file = read_geography_catalog(
        archive, settings["workbook"], settings.getint("header_row")
    )
    insert_raw_file(database, raw_file)
    load_inec_geography_tool(database, raw_file.file_id, catalog_year)
    provinces, cantons, parishes = populate_geography_dimensions(
        database, raw_file.file_id, catalog_year
    )
    LOGGER.info(
        "Domain | geografía INEC %d | provincias: %d | cantones: %d | parroquias y cabeceras: %d",
        catalog_year, provinces, cantons, parishes,
    )


def populate_noaa_enso(database: Path) -> None:
    config = ConfigParser(interpolation=None)
    with Path("config/enso.ini").open(encoding="utf-8") as config_file:
        config.read_file(config_file)
    settings = config["enso"]
    archive = Path(settings["archive"])
    download_roni(settings["url"], archive)
    raw_file = read_roni(archive)
    insert_raw_file(database, raw_file)
    load_roni_tool(database, raw_file.file_id)
    changed = populate_enso_dimension(
        database,
        raw_file.file_id,
        source=settings["source"],
        index_name=settings["index_name"],
        region=settings["region"],
        series_version=settings["series_version"],
        threshold=settings.getfloat("phase_threshold"),
        min_seasons=settings.getint("phase_min_seasons"),
    )
    LOGGER.info(
        "Domain | fuente: %s | índice: %s | registros totales: %d | cambios: %d",
        settings["source"], settings["index_name"], len(raw_file.records), changed,
    )


def main() -> None:
    """Configura y ejecuta los pasos registrados del pipeline."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config_path = Path("config/sipa.ini")
    config = ConfigParser(interpolation=None)
    config.optionxform = str
    with config_path.open(encoding="utf-8") as config_file:
        config.read_file(config_file)
    url = config.get("sipa", "url", fallback="").strip()
    if not url:
        raise ValueError(f"Falta la URL en la sección [sipa] de {config_path}.")
    header_row = config.getint("sipa", "header_row")
    if header_row < 1:
        raise ValueError(f"header_row debe ser mayor o igual a 1 en {config_path}.")
    price_sheets = dict(config.items("price_sheets"))
    if not price_sheets:
        raise ValueError(f"Faltan hojas en la sección [price_sheets] de {config_path}.")

    database_path = config.get("sqlite", "path", fallback="").strip()
    if not database_path:
        raise ValueError(f"Falta la ruta en la sección [sqlite] de {config_path}.")
    database = Path(database_path)
    domain_source = config.get("domain", "source_table", fallback="").strip()
    domain_prefix = config.get("domain", "prefix", fallback="").strip()
    if not domain_source or not domain_prefix:
        raise ValueError(f"Faltan source_table o prefix en la sección [domain] de {config_path}.")
    destination = Path("data/raw/src/sipa/xls_sipa_price.xlsx")
    steps: tuple[PipelineStep, ...] = (
        partial(download_sipa_prices, url, destination),
        partial(create_bronze_tables, database),
        partial(create_sipa_tool_table, database),
        partial(create_domain_dimensions, database),
        partial(create_market_prices_table, database),
        partial(
            load_sipa_bronze,
            destination,
            Path("data/raw/interim/sipa"),
            database,
            header_row=header_row,
            price_sheets=price_sheets,
        ),
        partial(populate_sipa_tool, database, price_sheets),
        partial(populate_inec_geography, database),
        partial(populate_market_prices, database, domain_source, domain_prefix),
        partial(populate_domain_time, database, config.getint("calendar", "forecast_years", fallback=20)),
        partial(populate_noaa_enso, database),
    )
    run_pipeline(steps)


if __name__ == "__main__":
    main()
