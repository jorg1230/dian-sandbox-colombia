#!/usr/bin/env python3
"""Genera sandbox/official/payroll_{fields,rules}.json a partir del Anexo Técnico oficial de Nómina Electrónica (PDF).

    python tools/extract_payroll.py ruta/Anexo-Tecnico-Documento-Soporte-de-Pago-de-Nomina-Electronica-V1.0.pdf

Fuente (reproducible):
- Documento Soporte de Pago de Nómina Electrónica, Anexo Técnico versión 1.0, adoptado por la Resolución DIAN 000013 del
  11 de febrero de 2021 (269 páginas; las resoluciones 000037/000063/000151 de 2021 y 000028 de 2022 solo movieron plazos,
  no cambiaron el anexo).
- Página: https://www.dian.gov.co/impuestos/Paginas/Sistema-de-Factura-Electronica/documento-soporte-de-pago-de-nomina-electronica.aspx
- Caja de herramientas (PDF "Anexo Tecnico Documento Soporte de Pago de Nómina Electrónica - V1.0", XSD V1.0.6 y XML de ejemplo V1.0.2):
  https://www.dian.gov.co/impuestos/factura-electronica/Documents/Caja-de-Herramientas-Nomina-Electronica-V1-0.zip

- payroll_fields.json: tablas de definición del numeral 3 (ID, elemento, tipo, formato, tamaño, padre, ocurrencia, XPath) de
  NominaIndividual (3.1) y NominaIndividualDeAjuste (3.2), más las listas de códigos del numeral 5.5 (campos de nómina).
- payroll_rules.json: tablas de reglas del numeral 6.1.1 y 6.1.2 (ID, efecto R/N, regla y mensaje oficial) más las reglas
  generales 90, 92 y VLR01. Clave: ID de la regla.
Requiere ``pdfplumber`` (solo para regenerar; el simulador lee los JSON). Las páginas están fijadas a la versión 1.0; con otra versión, ajuste PAGES.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pdfplumber

PAGES = {"fields": (14, 95), "rules": (182, 220), "codes": (120, 180)}
OUT = Path(__file__).resolve().parent.parent / "sandbox" / "official"
FIELD_COLS = ["id", "ns", "name", "desc", "type", "fmt", "size", "parent", "occ", "remarks", "version", "xpath"]
RULE_COLS = ["id", "effect", "name", "rule", "message", "version", "xpath"]
NO_SPACE = {"id", "ns", "name", "type", "fmt", "size", "parent", "occ", "version", "xpath", "effect"}
SOURCE = {
    "documento": "Anexo Técnico Documento Soporte de Pago de Nómina Electrónica",
    "version": "1.0",
    "resolucion": "000013 del 11 de febrero de 2021",
    "url": "https://www.dian.gov.co/impuestos/factura-electronica/Documents/Caja-de-Herramientas-Nomina-Electronica-V1-0.zip",
}


def _edges(table, gap=3):
    merged: list[float] = []
    for x in sorted({round(c[0], 1) for c in table.cells}):
        if not merged or x - merged[-1] > gap:
            merged.append(x)
    return merged


def _boundaries(page, table, edges):
    """Y de las líneas finas que separan las filas lógicas (la celda de la columna ID abarca toda la fila)."""
    x0, x1 = edges[0], edges[1]
    ys = sorted({round((r["top"] + r["bottom"]) / 2, 1) for r in page.rects
                 if r["bottom"] - r["top"] < 1.2 and r["x0"] >= x0 - 1.5 and r["x1"] <= x1 + 1.5
                 and r["x1"] - r["x0"] > 0.6 * (x1 - x0) and table.bbox[1] - 2 <= r["top"] <= table.bbox[3] + 2})
    merged: list[float] = []
    for y in ys:
        if not merged or y - merged[-1] > 1.5:
            merged.append(y)
    return merged


def _join(words, tight):
    """Une las palabras de una celda; un guion al final de renglón (corte de Word) no deja espacio: «AAAA-» + «MM-DD» = «AAAA-MM-DD»."""
    text = ""
    for i, w in enumerate(words):
        glue = tight or (i and len(words[i - 1]["text"]) > 1 and words[i - 1]["text"].endswith("-") and round(w["top"]) != round(words[i - 1]["top"]))
        text += ("" if glue or not i else " ") + w["text"]
    return re.sub(r"\s+", " ", text).strip()


def _rows(page, ncols, cols):
    out = []
    words = page.extract_words()
    for table in page.find_tables():
        edges = _edges(table)
        if len(edges) != ncols:
            continue
        bounds = _boundaries(page, table, edges)
        for top, bottom in zip(bounds, bounds[1:]):
            grouped: dict[str, list] = {c: [] for c in cols}
            for w in words:
                cy, cx = (w["top"] + w["bottom"]) / 2, (w["x0"] + w["x1"]) / 2
                if top < cy < bottom and edges[0] <= cx <= table.bbox[2] + 2:
                    grouped[cols[max(i for i, s in enumerate(edges) if cx >= s - 1)]].append(w)
            row = {}
            for name, ws in grouped.items():
                row[name] = _join(sorted(ws, key=lambda t: (round(t["top"]), t["x0"])), name in NO_SPACE)
            row["page"] = page.page_number
            if row[cols[0]] in ("ID", "#"):          # encabezado de la tabla
                continue
            out.append(row)
    return out


def _glue(rows, key):
    """Una fila lógica partida por un salto de página (sin ID ni elemento ni ocurrencia) se une a la anterior."""
    merged: list[dict] = []
    for r in rows:
        if merged and not r["id"] and not r["name"] and not r.get("occ", "x") and not r.get("effect"):
            for k, v in r.items():
                if k != "page" and v:
                    merged[-1][k] = (merged[-1][k] + ("" if k in NO_SPACE else " ") + v).strip()
        else:
            merged.append(r)
    return merged


def _general_rules(page):
    """Reglas 90, 92 y VLR01 (tabla con columnas fusionadas al inicio del numeral 6)."""
    out = []
    for table in page.find_tables():
        data = [[(c or "").replace("\n", " ").strip() for c in row] for row in table.extract()]
        if data and data[0][0] == "ID" and "Elemento" in data[0]:
            for row in data[1:]:
                cells = [c for c in row if c]
                if len(cells) >= 5:
                    out.append({"id": cells[0], "effect": cells[1], "name": "", "rule": re.sub(r"\s+", " ", cells[2]),
                                "message": re.sub(r"\s+", " ", cells[3]), "version": cells[4], "xpath": "", "page": page.page_number})
    return out


def _lists(pdf):
    """Listas de códigos de los numerales 5.1 a 5.5: ``{lista: {código: [textos de la fila]}}``."""
    out: dict[str, dict[str, list[str]]] = {}
    by_header = {"Ambiente de Destino": "Ambiente", "Periodo de Nómina": "PeriodoNomina", "Tipo de Contrato": "TipoContrato",
                 "Tipo de Trabajador": "TipoTrabajador", "Subtipo de Trabajador": "SubTipoTrabajador", "Tipo de Hora Extra o Recargo": "Porcentaje",
                 "Tipo de Incapacidad": "TipoIncapacidad", "Tipo de XML": "TipoXML", "Tipo de Nota de Ajuste": "TipoNota"}
    for n in range(PAGES["codes"][0], PAGES["codes"][1] + 1):
        for table in pdf.pages[n - 1].find_tables():
            rows = [[re.sub(r"\s+", " ", c).strip() for c in r if c and c.strip()] for r in table.extract()]
            rows = [r for r in rows if r]
            head = rows[0] if rows else []
            name = next((v for k, v in by_header.items() if k in head), None)
            if head[:2] == ["Código", "Significado"]:
                name = "TipoDocumento" if n == 120 else "PagoForma"
            elif head[:2] == ["Código", "Medio"]:
                name = "PagoMetodo"
            elif head[:2] == ["Código", "Divisa"]:
                name = "Moneda"
            elif "Nombre de idioma" in head:
                name = "Idioma"
            for r in rows[1:] if head and not head[0].isdigit() else rows:
                if name == "Idioma":
                    for i in (0, 3):
                        if len(r) >= i + 3 and re.fullmatch(r"[A-Za-z]{2}", r[i + 1]):
                            out.setdefault(name, {})[r[i + 1].lower()] = [r[i]]
                elif name == "PagoMetodo":
                    for i in (0, 2):
                        if len(r) >= i + 2:
                            out.setdefault(name, {})[r[i]] = [r[i + 1]]
                elif name == "Moneda":
                    if re.fullmatch(r"[A-Z]{3}", r[0]):
                        out.setdefault(name, {})[r[0]] = r[1:]
                elif name:
                    out.setdefault(name, {})[r[0]] = r[1:]
                elif len(r) >= 4 and re.fullmatch(r"\d{2}", r[0]) and re.fullmatch(r"\d{5}", r[1]):
                    out.setdefault("Municipio", {})[r[1]] = [r[3], r[0]]
                elif n in (143, 144) and len(r) % 3 == 0 and re.fullmatch(r"\d{2}", r[0]):
                    for i in range(0, len(r), 3):
                        out.setdefault("Departamento", {})[r[i]] = r[i + 1:i + 3]
            if head and "Nombre común" in head[0]:
                for r in rows[2:]:
                    k = next((i for i in range(len(r) - 1) if re.fullmatch(r"[A-Z]{2}", r[i]) and re.fullmatch(r"[A-Z]{3}", r[i + 1])), None)
                    if k is not None:
                        out.setdefault("Pais", {})[r[k]] = [r[0]]
    return out


def main(pdf_path: str) -> None:
    pdf = pdfplumber.open(pdf_path)
    fields = [r for n in range(PAGES["fields"][0], PAGES["fields"][1] + 1) for r in _rows(pdf.pages[n - 1], 12, FIELD_COLS)]
    fields = _glue(fields, "id")
    for f in fields:
        f["doc"] = "NominaIndividualDeAjuste" if f["xpath"].startswith("/NominaIndividualDeAjuste") else "NominaIndividual"
        f["desc"] = re.sub(r"\s+", " ", f["desc"])
        f["remarks"] = re.sub(r"\s+", " ", f["remarks"])
    rules = _general_rules(pdf.pages[PAGES["rules"][0] - 1])
    rules += _glue([r for n in range(PAGES["rules"][0], PAGES["rules"][1] + 1) for r in _rows(pdf.pages[n - 1], 7, RULE_COLS)], "id")
    by_id: dict[str, dict] = {}
    for r in rules:
        if r["effect"] in ("R", "N"):
            r["doc"] = ("NominaIndividualDeAjuste" if r["xpath"].startswith("/NominaIndividualDeAjuste")
                        else "NominaIndividual" if r["xpath"].startswith("/NominaIndividual") else "")
            by_id.setdefault(r["id"], r)
    (OUT / "payroll_fields.json").write_text(
        json.dumps({"source": SOURCE, "fields": fields, "lists": _lists(pdf)}, ensure_ascii=False, indent=0), encoding="utf-8")
    (OUT / "payroll_rules.json").write_text(json.dumps({"source": SOURCE, "rules": by_id}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(fields)} campos, {len(by_id)} reglas ({sum(1 for r in by_id.values() if r['effect'] == 'R')} de rechazo)")


if __name__ == "__main__":
    main(sys.argv[1])
