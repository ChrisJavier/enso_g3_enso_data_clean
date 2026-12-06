"""Genera un diagnóstico JSON del DataFrame de precios y dimensiones."""

import argparse
import json
from collections.abc import Sequence
from configparser import ConfigParser
from pathlib import Path

from enso_g3_enso_data_clean.domain.forecasting import EnsoSeries


def configured_frame(config_path: Path, enso_path: Path, database: Path | None):
    from enso_g3_enso_data_clean.medallion.gold.infrastructure.profile_data import load_price_dataframe

    config = ConfigParser(interpolation=None)
    with config_path.open(encoding="utf-8") as source:
        config.read_file(source)
    with enso_path.open(encoding="utf-8") as source:
        config.read_file(source)
    database = database or Path(config["sqlite"]["path"])
    climate = config["enso"]
    enso = EnsoSeries(
        climate["source"], climate["index_name"], climate["region"], climate["series_version"]
    )
    return load_price_dataframe(database, enso)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Diagnóstico de los precios de la capa Oro.")
    parser.add_argument("--config", type=Path, default=Path("config/modeling.ini"))
    parser.add_argument("--enso-config", type=Path, default=Path("config/enso.ini"))
    parser.add_argument("--database", type=Path)
    args = parser.parse_args(argv)

    try:
        from enso_g3_enso_data_clean.medallion.gold.preprocessing.profiling.market_prices import (
            profile_price_dataframe,
        )
    except ModuleNotFoundError as error:
        if error.name != "pandas":
            raise
        parser.error('Instala pandas con python -m pip install -e ".[analysis]".')

    frame = configured_frame(args.config, args.enso_config, args.database)
    print(json.dumps(profile_price_dataframe(frame), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
