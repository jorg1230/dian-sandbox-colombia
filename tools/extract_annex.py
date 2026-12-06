#!/usr/bin/env python3
"""Genera sandbox/official/{fields,rules}.json a partir del Anexo Técnico oficial de la DIAN (PDF).

    python tools/extract_annex.py ruta/Anexo-Tecnico-Factura-Electronica-de-Venta-vr-1-9.pdf

- fields.json: tablas de definición de la sección 6 (ID, elemento, tipo, formato, tamaño, padre, ocurrencia, XPath).
- rules.json:  tablas de reglas de la sección 8 (ID, efecto R/N, regla y mensaje oficial).
Requiere ``pdfplumber`` (solo para regenerar; el simulador lee los JSON). El anexo se baja de
https://www.dian.gov.co/impuestos/factura-electronica/Documents/Anexo-Tecnico-Factura-Electronica-de-Venta-vr-1-9.pdf
Las páginas están fijadas a la versión 1.9 (resolución 000165 del 1 de noviembre de 2023); con otra versión, ajuste PAGES.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pdfplumber

PAGES = {"fields": (15, 330), "rules": (373, 640)}
OUT = Path(__file__).resolve().parent.parent / "sandbox" / "official"
ID_RE = re.compile(r"^[A-Z]{1,4}\d{2,3}[a-z]{0,2}$")
FIELD_COLS = ["id", "ns", "name", "desc", "type", "fmt", "size", "parent", "occ", "remarks", "version", "xpath"]
RULE_COLS = ["id", "effect", "element", "rule", "message", "version", "xpath"]
NO_SPACE = {"id", "ns", "name", "parent", "xpath", "occ", "type", "fmt", "size", "version", "effect"}


def _edges(table, gap):
    merged: list[float] = []
    for x in sorted({round(c[0], 1) for c in table.cells}):
        if not merged or x - merged[-1] > gap:
            merged.append(x)
    return merged


def _rows(page, ncols, gap, cols):
    out, words = [], None
    for table in page.find_tables():
        edges = _edges(table, gap)
        if len(edges) == ncols + 1 and edges[-1] > 500:            # algunas páginas traen un borde extra a la derecha (columna vacía)
            edges = edges[:ncols]
        if len(edges) != ncols:
            continue
        words = words or page.extract_words()
        rects = [r for r in page.rects if r["x0"] <= edges[0] + 6 and r["x1"] <= edges[1] + 6 and r["bottom"] - r["top"] > 6]
        for w in words:
            if not ID_RE.match(w["text"]) or w["x0"] > edges[1]:
                continue
            cy = (w["top"] + w["bottom"]) / 2
            cand = [r for r in rects if r["top"] - 1 <= cy <= r["bottom"] + 1]
            if not cand:
                continue
            cell = max(cand, key=lambda r: r["bottom"] - r["top"])      # la celda del ID abarca toda la altura de la fila
            grouped: dict[str, list] = {c: [] for c in cols}
            for x in words:
                if cell["top"] - 0.5 <= (x["top"] + x["bottom"]) / 2 <= cell["bottom"] + 0.5:
                    grouped[cols[max((i for i, s in enumerate(edges) if x["x0"] >= s - 1), default=0)]].append(x)
            row = {}
            for name, ws in grouped.items():
                text = [t["text"] for t in sorted(ws, key=lambda t: (round(t["top"]), t["x0"]))]
                row[name] = ("".join(text) if name in NO_SPACE else " ".join(text)).strip()
            row["page"] = page.page_number
            out.append(row)
    return out


def main(pdf_path: str) -> None:
    pdf = pdfplumber.open(pdf_path)
    fields = [r for n in range(PAGES["fields"][0], PAGES["fields"][1] + 1) for r in _rows(pdf.pages[n - 1], 12, 3, FIELD_COLS)]
    rules = [r for n in range(PAGES["rules"][0], PAGES["rules"][1] + 1) for r in _rows(pdf.pages[n - 1], 7, 10, RULE_COLS)]
    by_id: dict[str, dict] = {}
    for r in rules:
        if r["effect"] in ("R", "N"):
            r["message"] = re.sub(r"\s+", " ", r["message"])
            r["rule"] = re.sub(r"\s+", " ", r["rule"])
            by_id.setdefault(r["id"], r)
    for f in fields:
        f["remarks"] = re.sub(r"\s+", " ", f["remarks"])
        f["desc"] = re.sub(r"\s+", " ", f["desc"])
    OUT.mkdir(exist_ok=True)
    (OUT / "fields.json").write_text(json.dumps(fields, ensure_ascii=False, indent=0), encoding="utf-8")
    (OUT / "rules.json").write_text(json.dumps(by_id, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(fields)} campos, {len(by_id)} reglas ({sum(1 for r in by_id.values() if r['effect'] == 'R')} de rechazo)")


if __name__ == "__main__":
    main(sys.argv[1])
