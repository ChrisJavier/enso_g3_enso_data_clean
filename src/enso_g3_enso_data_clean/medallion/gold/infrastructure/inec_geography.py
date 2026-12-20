"""Carga de las dimensiones geográficas de Oro desde Tool."""

from contextlib import closing
from pathlib import Path
from sqlite3 import connect

from .source_rows import normalized_rows

from ..domain.market_prices import is_missing


def _code(value: object, length: int) -> str | None:
    text = str(value).strip()
    if text.isascii() and text.isdecimal() and len(text) <= length:
        return text.zfill(length)
    return None


def _name(value: str) -> str:
    if is_missing(value):
        raise ValueError("Nombre ausente en un registro del catálogo geográfico con código.")
    return " ".join(value.split()).upper()


def populate_geography_dimensions(
    database: Path, file_id: str, catalog_year: int
) -> tuple[int, int, int]:
    """Carga provincias, cantones y parroquias en orden de dependencia."""
    provinces: dict[str, str] = {}
    cantons: dict[str, tuple[str, str]] = {}
    parishes: dict[str, tuple[str, str, str]] = {}
    with closing(connect(database)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        rows = db.execute(
            """
            SELECT tool_inec_geography.sheet_name, province_code, province_name,
                   canton_code, canton_name,
                   parish_code, parish_name, urban_code, urban_name
            FROM tool_inec_geography
            JOIN raw_records ON raw_records.record_id = tool_inec_geography.raw_record_id
            WHERE raw_records.file_id = ? AND catalog_year = ?
            """,
            (file_id, catalog_year),
        )
        for (
            sheet, province, province_name, canton, canton_name,
            parish, parish_name, urban, urban_name,
        ) in normalized_rows(rows):
            province_code = _code(province, 2)
            # El código 90 corresponde a zonas en estudio fuera de la jerarquía provincial.
            if province_code is None or province_code == "90":
                continue
            if sheet == "PROVINCIAS":
                provinces[province_code] = _name(province_name)
                continue
            canton_code = _code(canton, 4)
            if canton_code is None:
                raise ValueError(f"Código de cantón inválido en la provincia {province_code}.")
            if sheet == "CANTONES":
                cantons[canton_code] = (_name(canton_name), province_code)
                continue
            parish_code = _code(parish, 6)
            if parish_code is None:
                raise ValueError(f"Código de parroquia inválido en el cantón {canton_code}.")
            kind = "CABECERA CANTONAL" if parish_code.endswith("50") else "RURAL"
            parishes[parish_code] = (_name(parish_name), canton_code, kind)
            urban_code = _code(urban, 6)
            if urban_code is not None:
                parishes[urban_code] = (_name(urban_name), canton_code, "URBANA")

        if not all((provinces, cantons, parishes)):
            raise ValueError("El clasificador no contiene los tres niveles geográficos.")

        db.executemany(
            """
            INSERT INTO dom_dim_province (catalog_year, province_code, province_name) VALUES (?, ?, ?)
            ON CONFLICT(catalog_year, province_code) DO UPDATE SET
                province_name = excluded.province_name
            WHERE dom_dim_province.province_name IS NOT excluded.province_name
            """,
            ((catalog_year, code, name) for code, name in provinces.items()),
        )
        db.executemany(
            """
            INSERT INTO dom_dim_canton VALUES (?, ?, ?, ?)
            ON CONFLICT(catalog_year, canton_code) DO UPDATE SET
                canton_name = excluded.canton_name, province_code = excluded.province_code
            WHERE dom_dim_canton.canton_name IS NOT excluded.canton_name
               OR dom_dim_canton.province_code IS NOT excluded.province_code
            """,
            ((catalog_year, code, *values) for code, values in cantons.items()),
        )
        db.executemany(
            """
            INSERT INTO dom_dim_parish VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(catalog_year, parish_code) DO UPDATE SET
                parish_name = excluded.parish_name, canton_code = excluded.canton_code,
                parish_type = excluded.parish_type
            WHERE dom_dim_parish.parish_name IS NOT excluded.parish_name
               OR dom_dim_parish.canton_code IS NOT excluded.canton_code
               OR dom_dim_parish.parish_type IS NOT excluded.parish_type
            """,
            ((catalog_year, code, *values) for code, values in parishes.items()),
        )
    return len(provinces), len(cantons), len(parishes)
