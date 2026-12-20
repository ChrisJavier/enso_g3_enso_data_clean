"""Cuenta ausencias por columna en las fuentes Tool y en las tablas de Oro."""

from contextlib import closing
from pathlib import Path
from sqlite3 import connect

from ...domain.market_prices import is_missing


def empty_group(columns):
    return {"filas": 0, "columnas": {
        c: {"nulos": 0, "vacios": 0, "marcadores": 0} for c in columns
    }}


def audit_source_columns(database: Path):
    report = {}
    with closing(connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        tables = db.execute("""
            SELECT name FROM sqlite_master WHERE type='table'
            AND (name GLOB 'tool_*' OR name GLOB 'dom_*') ORDER BY name
        """).fetchall()
        for (table,) in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            rows = db.execute(f"SELECT * FROM {quoted}")
            columns = [column[0] for column in rows.description]
            prefix = columns.index("prefix") if table == "dom_market_prices" else None
            if prefix is None:
                report[table] = empty_group(columns)
            for row in rows:
                key = table if prefix is None else f"{table}/{row[prefix]}"
                if key not in report:
                    report[key] = empty_group(columns)
                group = report[key]
                group["filas"] += 1
                for name, value in zip(columns, row):
                    if value is None:
                        group["columnas"][name]["nulos"] += 1
                    elif isinstance(value, str):
                        if not value.strip():
                            group["columnas"][name]["vacios"] += 1
                        elif is_missing(value):
                            group["columnas"][name]["marcadores"] += 1
    return report
