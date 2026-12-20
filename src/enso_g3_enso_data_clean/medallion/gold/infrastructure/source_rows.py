"""Lectura de Tool con una representación común de las ausencias al entrar en Oro."""

from sqlite3 import Row

from ..domain.market_prices import is_missing


def normalized_rows(cursor):
    def normalize(value):
        if isinstance(value, str):
            return None if is_missing(value) else value.strip()
        return value

    def normalized_row(cursor, values):
        return Row(cursor, tuple(normalize(value) for value in values))

    cursor.row_factory = normalized_row
    return cursor
