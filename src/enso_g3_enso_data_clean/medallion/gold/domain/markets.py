"""Catálogo de nombres comerciales y equivalencias de las fuentes al entrar en Oro."""

import re
from collections import defaultdict
from difflib import SequenceMatcher
from functools import lru_cache

from .market_prices import normalize_text


# Clave publicada, nombre del recinto y siglas documentadas del mercado u operador.
MARKETS = {
    "CUENCA - EL ARENAL": ("MERCADO EL ARENAL DE CUENCA", None),
    "SANTA ISABEL - PEÑAS BLANCAS": ("MERCADO PEÑAS BLANCAS DE SANTA ISABEL", None),
    "GUARANDA - 24 DE MAYO": ("MERCADO 24 DE MAYO DE GUARANDA", None),
    "AZOGUES - 5 DE AGOSTO": ("MERCADO MAYORISTA 5 DE AGOSTO DE AZOGUES", None),
    "BOLIVAR-CARCHI": ("MERCADO DE BOLÍVAR (CARCHI)", None),
    "SAN GABRIEL - CARCHI": ("MERCADO AGROGANADERO DE SAN GABRIEL", None),
    "LATACUNGA": ("MERCADO MAYORISTA DE LATACUNGA", None),
    "PLAZA ELOY ALFARO": ("PLAZA ELOY ALFARO DE SALCEDO", None),
    "SALCEDO - PLAZA AMERICA": ("MERCADO AMÉRICA DE SALCEDO", None),
    "RIOBAMBA - EP-EMMPA": ("MERCADO DE PRODUCTORES AGRÍCOLAS SAN PEDRO DE RIOBAMBA", "EP-EMMPA"),
    "MACHALA - MERCADO MAYORISTA": ("MERCADO MAYORISTA DE MACHALA", None),
    "GUAYAQUIL - TTV": ("TERMINAL DE TRANSFERENCIA DE VÍVERES DE GUAYAQUIL", "TTV"),
    "MILAGRO - MERCADO DE TRANSFERENCIA": ("MERCADO DE TRANSFERENCIA DE MILAGRO", None),
    "IBARRA - COMERCIBARRA": ("MERCADO MAYORISTA DE IBARRA", "COMERCIBARRA"),
    "CATAMAYO - CENTRO DE TRANSFERENCIA MAYORISTA": ("CENTRO DE TRANSFERENCIA MAYORISTA MUNICIPAL DE CATAMAYO DESPENSA DEL SUR", None),
    "LOJA - CENTRO DE TRANSFERENCIA COMERCIAL MAYORISTA PUERTO SECO": ("CENTRO DE TRANSFERENCIA COMERCIAL MAYORISTA DE LOJA PUERTO SECO", None),
    "BABAHOYO - 4 DE MAYO": ("MERCADO MUNICIPAL 4 DE MAYO DE BABAHOYO", None),
    "MANTA - EL MADRUGADOR": ("MERCADO MAYORISTA EL MADRUGADOR DE MANTA", None),
    "PORTOVIEJO": ("MERCADO BARRIAL N.º 2 DE PORTOVIEJO", None),
    "MACHACHI - FERIA DE PROD. AGRICOLAS": ("FERIA DE PRODUCTOS AGRÍCOLAS DE MACHACHI", None),
    "QUITO MMQ-EP": ("MERCADO MAYORISTA DE QUITO", "MMQ-EP"),
    "AMBATO EP-EMA": ("MERCADO MAYORISTA DE AMBATO", "EP-EMA"),
    "STO. DOMINGO": ("MERCADO MAYORISTA DE SANTO DOMINGO DE LOS TSÁCHILAS", None),
    "SANTO DOMINGO DE LOS TSACHILAS": ("MERCADO MAYORISTA DE SANTO DOMINGO DE LOS TSÁCHILAS", None),
    "LA LIBERTAD - ASOPROCOMPRA": ("MERCADO ASOPROCOMPRA DE LA LIBERTAD", "ASOPROCOMPRA"),
    "MERCADO AGUAS VERDES": ("MERCADO DE AGUAS VERDES (PERÚ)", None),
}

for alias in ("BOLIVAR", "MERCADO DE BOLIVAR"):
    MARKETS[alias] = MARKETS["BOLIVAR-CARCHI"]

LOOKUP = {normalize_text(key, uppercase=True): entry for alias, entry in MARKETS.items()
          for key in (alias, entry[0])}

ABBREVIATIONS = {"MDO": "MERCADO", "MCDO": "MERCADO", "MERC": "MERCADO", "MAY": "MAYORISTA"}
CONNECTORS = {"DE", "DEL", "EL", "LA", "LOS", "LAS"}


def market_tokens(name):
    words = re.findall(r"[^\W_]+", name, re.UNICODE)
    return tuple(sorted(ABBREVIATIONS.get(w, w) for w in words if w not in CONNECTORS))


SIGNATURES = defaultdict(set)
for alias, entry in MARKETS.items():
    full, acronym = entry
    labels = [alias, full]
    if acronym:
        labels.extend((acronym, acronym.replace("-", ""), full + " " + acronym,
                       full + " " + acronym.replace("-", "")))
    for label in labels:
        SIGNATURES[market_tokens(normalize_text(label, uppercase=True))].add(entry)

# Nombre histórico usado en la cobertura de precios del INEC 2014.
SIGNATURES[market_tokens("MERCADO MAYORISTA DEL SUR DE QUITO")].add(MARKETS["QUITO MMQ-EP"])


@lru_cache(maxsize=1024)
def match_market(name):
    key = normalize_text(name, uppercase=True)
    if not key or key in LOOKUP:
        return LOOKUP.get(key)
    tokens = market_tokens(key)
    matches = SIGNATURES.get(tokens, set())
    if not matches:
        # Solo corrige una errata en la descripción. La localidad y el resto de
        # los términos deben identificar exactamente una entrada del catálogo.
        matches = set()
        for i, word in enumerate(tokens):
            for descriptor in ("MERCADO", "MAYORISTA", "TRANSFERENCIA", "MUNICIPAL"):
                similarity = SequenceMatcher(None, word, descriptor).ratio()
                if word != descriptor and similarity >= 0.85:
                    fixed = tuple(sorted((*tokens[:i], descriptor, *tokens[i+1:])))
                    matches.update(SIGNATURES.get(fixed, ()))
    return next(iter(matches)) if len(matches) == 1 else None


def canonical_market_name(name):
    match = match_market(name)
    return match[0] if match else name
