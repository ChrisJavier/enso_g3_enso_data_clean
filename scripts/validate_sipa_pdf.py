"""Contrasta las primeras cinco filas de tres paneles con una transcripción visual."""

import argparse
from collections import Counter
from configparser import ConfigParser
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

import pymupdf

from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_ocr import table_words
from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_products import key, panel_rows


def score(words, width, header, sample, reference, *, show_errors=False):
    counts = Counter()
    heading = key(header)
    period_ok = key(f"{sample['year']} {sample['period']} quincena") in heading
    for i, province in enumerate(reference["provinces"]):
        rows = panel_rows(words, width, i, province, sample["months"])
        for j, product in enumerate(reference["products"]):
            name, values = rows[j] if j < len(rows) else ("", ["",""])
            matched = period_ok and name == key(product)
            if show_errors and not matched:
                print(f"{sample['member']} p.1 | {province} | {product} | etiqueta leída: {name!r}")
            counts["rows"] += 1
            counts["rows_ok"] += matched
            for month, actual, expected in zip(sample["months"], values, sample["prices"][i][j].split("/"), strict=True):
                field = "missing" if expected == "-" else "prices"
                counts[field] += 1
                counts[field+"_ok"] += matched and actual == expected
                if show_errors and actual != expected:
                    print(f"{sample['member']} p.1 | {province} | {product} | {month}: {actual!r}, esperado {expected}")
    return counts


def quality_status(counts):
    if not counts["rows"] or not counts["prices"]:
        return "sin_evaluar"
    if all(10 * counts[k + "_ok"] >= 9 * counts[k] for k in ("rows", "prices")):
        return "aprobado"
    return "revision"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tessdata", type=Path, required=True)
    parser.add_argument("--show-errors", action="store_true", help="Muestra las discrepancias con el PDF")
    parser.add_argument("--report", type=Path, default=Path("data/raw/interim/sipa_pdf/calidad.json"))
    args = parser.parse_args()
    config = ConfigParser(interpolation=None)
    config.read("config/sipa.ini", encoding="utf-8")
    directory = Path(config["sipa_pdf"]["archive_dir"])
    reference = json.loads(Path("tests/fixtures/sipa_pdf_reference.json").read_text(encoding="utf-8"))
    total, baseline = Counter(), Counter()
    reports = {}
    for archive in sorted(directory.glob(config["sipa_pdf"]["archive_pattern"])):
        with ZipFile(archive) as bundle:
            for member in bundle.namelist():
                if member.lower().endswith(".pdf"):
                    reports[archive.name, member] = dict(archivo_zip=archive.name, pdf=member, estado="sin_evaluar")
    for sample in reference["samples"]:
        with ZipFile(directory / f"sipa_pdf_{sample['archive']}.zip") as bundle:
            member, = [n for n in bundle.namelist() if n.endswith("/"+sample["member"])]
            content = bundle.read(member)
            with pymupdf.open(stream=content, filetype="pdf") as doc:
                page = doc[0]
                header = page.get_text(clip=pymupdf.Rect(0,0,page.rect.width,page.rect.height/6))
                baseline.update(score(page.get_text("words"),page.rect.width,header,sample,reference))
                words, method = table_words(page,args.tessdata)
                result = score(words,page.rect.width,header,sample,reference,show_errors=args.show_errors)
                status = quality_status(result)
                reports[Path(bundle.filename).name, member].update(
                    estado=status, sha256=sha256(content).hexdigest(), pagina_evaluada=1,
                    metodo=method, filas=result["rows"], filas_correctas=result["rows_ok"],
                    precios=result["prices"], precios_correctos=result["prices_ok"],
                )
                print(member, status, method, dict(result), flush=True)
                total.update(result)
    print("Solo texto nativo:", dict(baseline))
    print("Extracción por zona:", dict(total))
    states = Counter(row["estado"] for row in reports.values())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps({"umbral_porcentaje": 90, "resumen": states,
                                       "archivos": list(reports.values())},
                                      ensure_ascii=False, indent=2), encoding="utf-8")
    print("Estado por PDF:", dict(states))
    if not reports or states["aprobado"] != len(reports):
        raise SystemExit("Lote pendiente: cada PDF requiere ambas métricas de al menos 90 %.")


if __name__ == "__main__":
    main()
