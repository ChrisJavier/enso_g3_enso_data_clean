"""Entrada de compatibilidad con el módulo anterior."""

from enso_g3_enso_data_clean.medallion.pipeline import (
    main,
    run_pipeline,
    load_sipa_bronze,
    populate_sipa_tool,
    populate_market_prices,
    populate_domain_time,
    populate_inec_geography,
    populate_noaa_enso,
    read_inec_geography_config,
)


if __name__ == "__main__":
    main()
