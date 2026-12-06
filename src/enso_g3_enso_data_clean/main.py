"""Punto de entrada y orquestador del pipeline."""

import logging
from collections.abc import Callable, Mapping, Sequence
from configparser import ConfigParser
from functools import partial
from pathlib import Path

from enso_g3_enso_data_clean.infrastructure.domain.dimensions import (
    create_domain_dimensions,
    populate_time_dimension,
)
from enso_g3_enso_data_clean.infrastructure.domain.inec_geography import (
    populate_geography_dimensions,
)
from enso_g3_enso_data_clean.infrastructure.domain.market_prices import (
    create_market_prices_table,
    extract_market_prices,
    insert_market_prices,
)
from enso_g3_enso_data_clean.infrastructure.raw.inec_geography import (
    download_geography_catalog,
    read_geography_catalog,
)
from enso_g3_enso_data_clean.infrastructure.raw.sipa import (
    download_sipa_prices,
    extract_sipa_prices,
)
from enso_g3_enso_data_clean.infrastructure.raw.sqlite import (
    create_bronze_tables,
    insert_raw_file,
)
from enso_g3_enso_data_clean.infrastructure.tool.inec_geography import (
    load_inec_geography_tool,
)
from enso_g3_enso_data_clean.infrastructure.tool.sipa import (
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
    result = extract_market_prices(database, source_table, prefix=prefix)
    inserted = insert_market_prices(database, result.records, prefix=prefix)
    nulls = result.missing + result.invalid
    LOGGER.info(
        "Domain | fuente: %s | tabla de origen: %s | registros totales: %d "
        "| registros insertados: %d | total_duplicados: %d | nulos: %d "
        "| formato de fecha: YYYY-MM (year y month enteros)",
        prefix, source_table, len(result.records), inserted, result.duplicates,
        sum(nulls.values()),
    )
    LOGGER.info(
        "Domain | nulos por campo: %s | conversiones inválidas: %s "
        "| valores no positivos: %s | rangos numéricos (mín., máx.): %s",
        dict(nulls), dict(result.invalid), dict(result.non_positive), result.numeric_ranges,
    )


def populate_domain_time(database: Path) -> None:
    inserted = populate_time_dimension(database)
    LOGGER.info("Domain | dimensión de tiempo | meses insertados: %d", inserted)


def populate_inec_geography(database: Path) -> None:
    config = ConfigParser(interpolation=None)
    with Path("config/inec_geography.ini").open(encoding="utf-8") as config_file:
        config.read_file(config_file)
    settings = config["inec_geography"]
    archive = Path(settings["archive"])
    catalog_year = settings.getint("catalog_year")
    download_geography_catalog(settings["url"], archive, settings["workbook"])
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
        partial(create_market_prices_table, database),
        partial(create_domain_dimensions, database),
        partial(
            load_sipa_bronze,
            destination,
            Path("data/raw/interim/sipa"),
            database,
            header_row=header_row,
            price_sheets=price_sheets,
        ),
        partial(populate_sipa_tool, database, price_sheets),
        partial(populate_market_prices, database, domain_source, domain_prefix),
        partial(populate_domain_time, database),
        partial(populate_inec_geography, database),
    )
    run_pipeline(steps)


if __name__ == "__main__":
    main()
