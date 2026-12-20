"""Prepara la tabla analítica y registra los resultados de limpieza."""

import argparse
import json
import logging
from configparser import ConfigParser
from pathlib import Path

from enso_g3_enso_data_clean.medallion.interfaces.profile_data import configured_frame
from enso_g3_enso_data_clean.medallion.gold.preprocessing.profiling.source_columns import audit_source_columns


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path("config/modeling.ini"))
    parser.add_argument("--enso-config", type=Path, default=Path("config/enso.ini"))
    parser.add_argument("--database", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("data/modeling/cleaning"))
    args = parser.parse_args()
    try:
        from enso_g3_enso_data_clean.medallion.gold.preprocessing.cleaning.market_prices import (
            clean_prices,
        )
        from enso_g3_enso_data_clean.medallion.gold.preprocessing.cleaning.model_columns import (
            validate_model_columns,
        )
        from enso_g3_enso_data_clean.medallion.gold.preprocessing.outliers.market_prices import (
            validate_price_outliers,
        )
    except ModuleNotFoundError as error:
        if error.name != "pandas":
            raise
        parser.error('Instala pandas con python -m pip install -e ".[analysis]".')
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    frame = configured_frame(args.config, args.enso_config, args.database)
    cleaned, report = clean_prices(frame)
    report["columnas_para_modelos"] = {}
    for variant, with_enso in (("sin_enso", False), ("con_enso", True)):
        audit = validate_model_columns(cleaned, with_enso=with_enso)
        report["columnas_para_modelos"][variant] = audit
        logging.info("%s | requeridas=%d | excluidas=%d | ausentes=%s | sin datos=%s",
                     variant, len(audit["requeridas"]), len(audit["excluidas"]),
                     audit["ausentes"], audit["requeridas_sin_datos"])
    args.output_dir.mkdir(exist_ok=True, parents=True)
    config = ConfigParser(interpolation=None)
    config.read(args.config, encoding="utf-8")
    report["auditoria_por_fuente"] = audit_source_columns(args.database or Path(config["sqlite"]["path"]))
    # Usa las series observadas en Oro antes de las imputaciones exploratorias.
    flagged, report["outliers"] = validate_price_outliers(
        frame, config.getint("outliers", "window_months", fallback=24),
        config.getint("outliers", "min_months", fallback=12),
        config.getfloat("outliers", "iqr_multiplier", fallback=1.5),
    )
    flagged.to_csv(args.output_dir / "outliers.csv", index=False)
    logging.info("outliers %s", json.dumps(report["outliers"]))
    cleaned.to_csv(args.output_dir / "market_prices.csv", index=False)
    for field, metrics in report["columnas"].items():
        logging.info("%s %s", field, json.dumps(metrics, ensure_ascii=False))
    for section in ("total", "validacion_geografia"):
        logging.info("%s %s", section, json.dumps(report[section]))
    (args.output_dir / "quality.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
