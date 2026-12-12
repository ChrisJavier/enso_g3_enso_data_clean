"""Localiza filas de limón, papa, arroz y pimiento en las páginas de Bronce."""

import argparse
from collections import Counter
from configparser import ConfigParser
from contextlib import ExitStack, closing
import csv
from hashlib import sha256
import json
from pathlib import Path
from sqlite3 import connect
from zipfile import ZipFile

import pymupdf

from enso_g3_enso_data_clean.medallion.bronze.infrastructure.sipa_pdf_products import (
    CellReader, FAMILIES, MONTHS, PROVINCES, candidates, product_key,
)


def check_reference(rows):
    reference = json.loads(Path("tests/fixtures/sipa_pdf_productos_octubre_2026.json").read_text(encoding="utf-8"))
    metrics = {family: Counter() for family in sorted(FAMILIES)}
    for sample in reference["samples"]:
        family = sample["product"]
        for province, pair in zip(reference["provinces"], sample["values"], strict=True):
            matches = [r for r in rows if r["archivo"].endswith(reference["member_suffix"])
                       and r["pagina"] == sample["page"] and r["provincia"] == province
                       and r["anio"] == 2026 and r["mes"] == "octubre" and r["quincena"] == sample["period"]
                       and product_key(r["producto"]) == reference["labels"][family]]
            located = len(matches) == 1
            valid = located and matches[0]["estado_periodo"] == "coincide"
            stats = metrics[family]
            stats["filas"] += 1
            stats["filas_correctas"] += valid
            exact = valid
            transcribed = located
            for column, expected in zip(("anterior", "actual"), pair.split("/"), strict=True):
                field = "guiones" if expected == "-" else "precios"
                stats[field] += 1
                same_value = located and matches[0][column].replace(",", ".") == expected
                correct = valid and same_value
                stats[field+"_correctos"] += correct
                exact = exact and correct
                transcribed = transcribed and same_value
            stats["filas_exactas"] += exact
            stats["filas_transcritas_exactas"] += transcribed
    return metrics


def coverage(db, rows):
    """Cuenta todas las páginas, incluso cuando ninguna produjo filas prioritarias."""
    reports = {}
    for fid, checksum, archive, member, method, count in db.execute("""
        SELECT file_id, sha256, json_extract(payload_json,'$.archive'), json_extract(payload_json,'$.member'),
               json_extract(payload_json,'$.table_word_method'), count(*)
        FROM raw_records JOIN raw_files USING(file_id)
        WHERE source='sipa_pdf' AND extraction_method='pymupdf_native' GROUP BY 1,2,3,4,5
    """):
        report = reports.setdefault(fid, dict(file_id=fid, sha256=checksum, zip=archive, archivo=member,
                                    paginas={}, filas=Counter(), revisar_formato=0,
                                    revisar_discrepancia=0, revisar_periodo=0))
        report["paginas"][method or "pendientes"] = count
    lookup = {}
    for row in rows:
        report = reports[row["file_id"]]
        report["filas"][row["familia"]] += 1
        report["revisar_formato"] += row["estado_lectura"] == "revisar_formato"
        report["revisar_discrepancia"] += any(
            check["metodo"] == "discrepancia_pendiente"
            for check in row.get("revision_celdas", {}).values()
        )
        report["revisar_periodo"] += row["estado_periodo"] == "revisar_periodo"
        if row["provincia"] == "AZUAY":
            lookup.setdefault((row["file_id"], row["pagina"], row["familia"]), []).append(row)
    with Path("tests/fixtures/sipa_pdf_azuay_precios.csv").open(encoding="utf-8") as stream:
        samples = {r["sha256"]: r for r in csv.DictReader(stream)}
    october_reference = json.loads(Path("tests/fixtures/sipa_pdf_productos_octubre_2026.json").read_text(encoding="utf-8"))
    labels = {"limon": {"limon sutil"}, "papa": {"papa super chola", "papa superchola"},
              "arroz": {"arroz pilado natural grano largo"}, "pimiento": {"pimiento"}}
    for fid, report in reports.items():
        sample = samples.get(report["sha256"])
        stats = Counter()
        if sample:
            report["muestra"] = "Azuay, primer boletín impreso, páginas 1 y 2"
            report["diferencias_muestra"] = []
            for family in sorted(FAMILIES):
                found = lookup.get((fid, 2 if family == "arroz" else 1, family), [])
                located = (len(found) == 1 and product_key(found[0]["producto"]) in labels[family]
                           and found[0]["anio"] == int(sample["anio"])
                           and found[0]["quincena"] == sample["quincena"]
                           and found[0]["mes"] == MONTHS[int(sample["mes"])-1])
                matched = located and found[0]["estado_periodo"] == "coincide"
                stats["filas"] += 1
                stats["filas_correctas"] += matched
                exact = matched
                transcribed = located
                if not matched:
                    report["diferencias_muestra"].append(dict(familia=family, campo="fila",
                        coincidencias=len(found), periodo_tabla=[r["columna_actual"] for r in found]))
                for col, expected in zip(("anterior", "actual"), sample[family].split("/"), strict=True):
                    field = "guiones" if expected == "-" else "precios"
                    stats[field] += 1
                    value = found[0][col].replace(",", ".") if len(found) == 1 else None
                    stats[field+"_correctos"] += matched and value == expected
                    exact = exact and value == expected
                    transcribed = transcribed and value == expected
                    if value != expected:
                        report["diferencias_muestra"].append(dict(familia=family, campo=col,
                                                              leido=value, esperado=expected))
                stats["filas_exactas"] += exact
                stats["filas_transcritas_exactas"] += transcribed
        elif report["sha256"] == october_reference["sha256"]:
            report["muestra"] = "Tres provincias y dos quincenas"
            for metric in check_reference([row for row in rows if row["file_id"] == fid]).values():
                stats.update(metric)
        report["control_muestra"] = "sin_referencia"
        if stats:
            report["metricas_muestra"] = stats
            passed = (10 * stats["filas_correctas"] >= 9 * stats["filas"]
                      and 10 * stats["precios_correctos"] >= 9 * stats["precios"])
            report["control_muestra"] = "aprobado" if passed else "revision"
    return sorted(reports.values(), key=lambda r: (r["zip"], r["archivo"]))


def write_file_audit(path, source, reports, rows):
    """Contrasta las posiciones extraídas con los paneles esperados en los ZIP originales."""
    by_document = {(r["zip"], r["archivo"], r["sha256"]): r for r in reports}
    with Path("tests/fixtures/sipa_pdf_control_adicional.csv").open(encoding="utf-8") as stream:
        independent = {r["sha256"]: r for r in csv.DictReader(stream)}
    slots = {}
    for row in rows:
        key = row["file_id"], row["pagina"], row["provincia"], row["familia"]
        slots.setdefault(key, []).append(row)
    records = []
    for archive in sorted(Path(source["archive_dir"]).glob(source["archive_pattern"])):
        with ZipFile(archive) as bundle:
            for member in sorted(bundle.namelist()):
                if not member.lower().endswith(".pdf"):
                    continue
                pdf = bundle.read(member)
                checksum = sha256(pdf).hexdigest()
                with pymupdf.open(stream=pdf, filetype="pdf") as doc:
                    page_count = doc.page_count
                report = by_document.get((archive.name, member, checksum), {})
                stats = Counter()
                for page in range(1, page_count+1):
                    families = FAMILIES - {"arroz"} if page % 2 else {"arroz"}
                    for province in PROVINCES:
                        for family in families:
                            matches = slots.get((report.get("file_id"), page, province, family), [])
                            stats["esperadas"] += 1
                            if len(matches) != 1:
                                stats["ausentes" if not matches else "multiples"] += 1
                                continue
                            stats["recuperadas"] += 1
                            row = matches[0]
                            if row["estado_lectura"] == "candidato" and row["presentacion"].strip():
                                stats["completas"] += 1
                                stats["periodo_coherente"] += row["estado_periodo"] == "coincide"
                counts = report.get("metricas_muestra", {})
                extra = {}
                sample = independent.get(checksum)
                if sample:
                    slot = (report.get("file_id"), int(sample["pagina"]), sample["provincia"], sample["familia"])
                    found = slots.get(slot, [])
                    exact = len(found) == 1
                    details = Counter()
                    for col in ("anterior", "actual"):
                        expected = sample[col].replace(",", ".")
                        read = found[0][col].replace(",", ".") if len(found) == 1 else ""
                        field = "guiones" if expected == "-" else "precios"
                        details[field] += 1
                        details[field+"_correctos"] += read == expected
                        exact = exact and read == expected
                    extra = {"control_adicional_fila_exacta": int(exact),
                             **{"control_adicional_"+k: details[k] for k in (
                                 "precios", "precios_correctos", "guiones", "guiones_correctos")}}
                records.append(dict(
                    zip=archive.name, archivo=member, sha256=checksum, paginas_pdf=page_count,
                    paginas_bronce=sum(report.get("paginas", {}).values()),
                    paginas_ocr=report.get("paginas", {}).get("native+ocr", 0),
                    filas_esperadas=stats["esperadas"], filas_recuperadas=stats["recuperadas"],
                    filas_completas=stats["completas"], filas_ausentes=stats["ausentes"],
                    posiciones_multiples=stats["multiples"],
                    completas_con_periodo_coherente=stats["periodo_coherente"],
                    completitud_pct=round(100*stats["completas"]/stats["esperadas"], 2),
                    muestra=report.get("control_muestra", "sin_referencia"),
                    **{f"muestra_{k}": counts.get(k,0) for k in (
                        "filas", "filas_correctas", "filas_exactas", "filas_transcritas_exactas", "precios", "precios_correctos",
                        "guiones", "guiones_correctos")},
                    **extra,
                ))
    if not records:
        raise ValueError("No hay PDF de origen para calcular la cobertura.")
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=dict.fromkeys(k for record in records for k in record))
        writer.writeheader()
        writer.writerows(records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tessdata", type=Path, help="Releer precios de formato dudoso con el modelo español")
    args = parser.parse_args()
    if args.tessdata and not (args.tessdata / "spa.traineddata").is_file():
        parser.error("Falta spa.traineddata en el directorio indicado.")
    cfg = ConfigParser(interpolation=None)
    cfg.read("config/sipa.ini", encoding="utf-8")
    path = Path(cfg["sqlite"]["path"]).resolve()
    out = Path("data/raw/interim/sipa_pdf/productos_prioritarios.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path.as_uri()+"?mode=ro", uri=True)) as db, ExitStack() as stack:
        db.execute("BEGIN")
        reader = CellReader(Path(cfg["sipa_pdf"]["archive_dir"]), args.tessdata, stack,
                            cfg["sipa_pdf"]["archive_pattern"]) if args.tessdata else None
        rows = list(candidates(db, reader))
        reports = coverage(db, rows)
    out.with_name("cobertura_productos.json").write_text(
        json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
    print("PDF:", len(reports), "| Con cuatro familias:", sum(len(r["filas"]) == 4 for r in reports))
    print("Control de muestras:", dict(Counter(r["control_muestra"] for r in reports)))
    with out.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False)+"\n")
    write_file_audit(out.with_name("reporte_por_pdf.csv"), cfg["sipa_pdf"], reports, rows)
    print(out, dict(Counter(r["familia"] for r in rows)))
    print("Control de octubre de 2026:", json.dumps(check_reference(rows), ensure_ascii=False))


if __name__ == "__main__":
    main()
