"""Coteja los casos del ZIP del INEC con Bronce y exige el 90 % por reporte."""

import json
from collections import Counter, defaultdict
from configparser import ConfigParser
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from sqlite3 import connect
from zipfile import ZipFile

import pyreadstat


def validate(db, archive, source, member, content):
    data, meta = pyreadstat.read_sav(BytesIO(content), output_format="dict", user_missing=True,
                                     disable_datetime_conversion=True, apply_value_formats=False)
    checksum = sha256(content).hexdigest()
    origin = json.dumps([archive.name, member, checksum]).encode()
    file_id = f"{source}:{sha256(origin).hexdigest()}"
    stored = defaultdict(list)
    for number, payload, method, status in db.execute("""
        SELECT row_number,payload_json,extraction_method,extraction_status
        FROM raw_records JOIN raw_files USING(file_id)
        WHERE file_id=? AND sha256=? AND source=? AND filename=? AND file_type='sav'
    """, (file_id, checksum, source, Path(member).name)):
        stored[number].append((payload, method, status))
    n = meta.number_rows
    missing = Counter()
    failures = []
    price_fields = [k for k in meta.column_names if k.startswith("Precio")]
    date_fields = [k for k in meta.column_names if k.startswith("Fecha")]
    with_quote = 0
    for i in range(n):
        values = [data[k][i] for k in meta.column_names]
        for k in ["Producto", *price_fields, *date_fields]:
            v = data[k][i]
            if v is None or isinstance(v, str) and not v.strip():
                missing[k] += 1
        with_quote += bool(str(data["Producto"][i] or "").strip()) and any(
            isinstance(data[k][i], (int, float)) and data[k][i] > 0 for k in price_fields)
        candidates = stored.get(i + 1, [])
        if len(candidates) == 1:
            raw, method, status = candidates[0]
            try:
                row = json.loads(raw)
            except (ValueError, TypeError):
                row = {}
            if (isinstance(row, dict) and method == "spss_sav" and status == "extracted"
                    and row.get("archive") == archive.name and row.get("member") == member
                    and row.get("headers") == meta.column_names and row.get("formats") == meta.original_variable_types
                    and row.get("values") == values):
                continue
        failures.append(i + 1)
    extra = sum(len(v) for k, v in stored.items() if k not in range(1, n + 1))
    correct = n - len(failures)
    return dict(archivo=member, sha256=checksum, esperados=n, correctos=correct,
                porcentaje=round(100 * correct / n, 2) if n else None, filas_con_error=failures,
                filas_fuera_de_rango=extra, aprobado=n > 0 and 10 * correct >= 9 * n and extra == 0,
                campos_fecha=date_fields, campos_precio=price_fields, vacios_en_origen=dict(missing),
                con_producto_y_precio_positivo=with_quote)


def main():
    cfg = ConfigParser(interpolation=None)
    cfg.read("config/sipa.ini", encoding="utf-8")
    settings = cfg["inec_price_reports"]
    archive = Path(settings["archive"])
    uri = Path(cfg["sqlite"]["path"]).resolve().as_uri() + "?mode=ro"
    with closing(connect(uri, uri=True)) as db, ZipFile(archive) as bundle:
        db.execute("BEGIN")
        reports = [validate(db, archive, settings["source"], entry.filename, bundle.read(entry))
                   for entry in bundle.infolist() if not entry.is_dir() and entry.filename.lower().endswith(".sav")]
    passed = bool(reports) and all(r["aprobado"] for r in reports)
    result = dict(umbral_pct=90, aprobado=passed, esperados=sum(r["esperados"] for r in reports),
                  correctos=sum(r["correctos"] for r in reports), archivos=reports)
    output = Path("data/raw/interim/inec_2014/calidad.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(output, result["correctos"], "/", result["esperados"])
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
