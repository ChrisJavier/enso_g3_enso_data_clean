"""Identidad comercial del producto antes de calcular promedios mensuales."""

import re
from unicodedata import normalize

from .market_prices import normalize_text


# Se conservan los calificativos salvo las equivalencias comerciales explícitas.
WORDS = {
    "AMBATENO": "AMBATEÑO", "AMBATENA": "AMBATEÑA", "PAITENA": "PAITEÑA",
    "MACHACHENA": "MACHACHEÑA", "IBARRENA": "IBARREÑA", "MAQUENO": "MAQUEÑO",
    "PEQUENA": "PEQUEÑA", "PEQUENO": "PEQUEÑO", "MORTINO": "MORTIÑO",
    "PINA": "PIÑA", "RINON": "RIÑON", "HAWUAIANA": "HAWAIANA",
    "PITHAJAYA": "PITAHAYA", "PITAJAYA": "PITAHAYA",
}
PLURALS = {
    "PAPAS": "PAPA", "CHOCLOS": "CHOCLO", "HUEVOS": "HUEVO", "UVAS": "UVA",
    "MANDARINAS": "MANDARINA", "MANZANAS": "MANZANA", "PERAS": "PERA",
    "HABAS": "HABA", "GUANABANAS": "GUANABANA", "GUAYABAS": "GUAYABA",
}
ALIASES = {
    "ARVEJA CUANTIUN": "ARVEJA QUANTUM",
    "ARVEJA TIERNA EN VAINA QUANTUM": "ARVEJA QUANTUM",
    "FREJOL TIERNO EN VAINA CARGA BELLO ROJO": "FREJOL CARGA BELLO",
    "FREJOL TIERNO EN VAINA CARGABELLO": "FREJOL CARGA BELLO",
    "PLATANO SEDA": "GUINEO SEDA",
    "NARANJILLA ROJA PALORA": "NARANJILLA PALORA",
    "PAPA UVILLA O BOLONA": "PAPA BOLONA",
    "PAPA LEONA BLANCA O CECILIA": "PAPA CECILIA",
    "PAPA FRIPAPA REDONDA": "PAPA FRIPAPA",
    "PAPA GABRIELA (SEMICHOLA)": "PAPA GABRIELA",
    "VERDE MAQUEÑO": "PLATANO MAQUEÑO",
    "FREJOL BOLA ROJA O GEMA": "FREJOL BOLA ROJO GEMA",
    "FREJOL TIERNO EN VAINA BOLA ROJA O GEMA": "FREJOL BOLA ROJO GEMA",
    "FREJOL TIERNO EN VAINA BOLA ROJO GEMA": "FREJOL BOLA ROJO GEMA",
    "LIMON MEYER": "LIMON MAYER",
    "LIMON MEYER GRANDE": "LIMON MAYER",
    "LIMON MEYER PAREJO": "LIMON MAYER",
    "LIMON MAYER GRANDE": "LIMON MAYER",
    "LIMON MAYER PAREJO": "LIMON MAYER",
    "PAPA PUZDA": "PAPA PUTZA",
    "PAPAYA CAMILLA": "PAPAYA CAMILA",
    "PAPAYA CAMILA ALARGADA GRANDE": "PAPAYA CAMILA",
    "PAPAYA CAMILLA ALARGADA GRANDE": "PAPAYA CAMILA",
    "PAPAYA CAMILA REDONDA GRANDE": "PAPAYA CAMILA",
    "PAPAYA CAMILLA REDONDA GRANDE": "PAPAYA CAMILA",
    "XSSS CANTALOUP CHAUPI": "CANTALOUP CHAUPI",
    "FRESA": "FRUTILLA",
    "MANDARINA MANDARINA DE LA SIERRA PAREJA": "MANDARINA DE LA SIERRA PAREJA",
    "MADURO DOMINICO": "PLATANO DOMINICO MADURO",
    "VERDE DOMINICO": "PLATANO DOMINICO VERDE",
    "VERDE BARRAGANETE": "PLATANO BARRAGANETE VERDE",
}


def normalize_product(value):
    if not isinstance(value, str):
        return None
    name = normalize_text(normalize("NFKC", value), uppercase=True)
    if not name:
        return None
    name = re.sub(r"[-–—]+", " ", name)
    name = re.sub(r"\bSUPER\s+CHOLA\b", "SUPERCHOLA", name)
    words = [WORDS.get(word, word) for word in name.split()]
    if not words:
        return None
    words[0] = PLURALS.get(words[0], words[0])
    if words[-1] in {"GRANDES", "MEDIANOS", "PEQUEÑOS"}:
        words[-1] = words[-1][:-1]
    name = " ".join(words)
    return ALIASES.get(name, name)
