"""Presentaciones comerciales. Los pesos aproximados y el contenido distinguen series."""

from .market_prices import normalize_text


UNSPECIFIED = "SIN ESPECIFICAR"
ALIASES = {
    "CAJAS": "CAJA",
    "GAVETAS": "GAVETA",
    "UNITARIO": "UNIDAD",
    "UNITARIA": "UNIDAD",
    "UNIDADES": "UNIDAD",
    "SACOS": "SACO",
    "MALLAS": "MALLA",
    "CARTONES": "CARTON",
    "QUINTALES": "QUINTAL",
    "QQ": "QUINTAL",
    "KILOGRAMO": "KG",
    "KILOGRAMOS": "KG",
}


def normalize_packaging(value):
    label = normalize_text(value, uppercase=True) if isinstance(value, str) else None
    return ALIASES.get(label, label)
