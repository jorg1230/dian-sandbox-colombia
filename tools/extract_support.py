#!/usr/bin/env python3
"""Genera sandbox/official/{support_fields,support_rules}.json a partir del Anexo Técnico oficial del documento soporte (PDF).

    python tools/extract_support.py ruta/Anexo-Tecnico-Documento-Soporte-No-Obligados.pdf "ruta/Version 1.1/Listas de valores"

Fuente (descargada el 2026-12-06 de la DIAN, mismo PDF que trae la «Caja de herramientas» del documento soporte, carpeta «Version 1.1»):
https://www.dian.gov.co/impuestos/factura-electronica/Documents/Anexo-Tecnico-Documento-Soporte-No-Obligados.pdf
«Anexo Técnico de documento soporte en adquisiciones efectuadas a sujetos no obligados a expedir factura de venta o documento
equivalente - Versión 1.1», Resolución 000167 del 30 de diciembre de 2021 (hoy compilada en la Resolución Única 000227 de 2025,
art. 1.5.2.5.1, que adopta la versión 1.1). El PDF tiene 267 páginas de anexo precedidas por 23 de imagen (la resolución):
las páginas de este script son las del archivo PDF, no las impresas (impresa = PDF - 23).

- support_fields.json: tablas de definición del numeral 8 (8.1 Invoice = DS, 8.2 CreditNote = NAS, 8.6 firma = DC):
  ID, ns, elemento, tipo, formato, tamaño, padre, ocurrencia, observaciones, versión, XPath.
- support_rules.json: tablas de reglas del numeral 10 (10.2 a 10.4): ID -> efecto (R rechazo / N notificación), regla, mensaje oficial, XPath.
  Las claves que empiezan por «_» no son reglas: «_fuente» (procedencia) y «_listas» (códigos de las listas del numeral 16, leídos de los
  archivos genericode «Listas de valores» de la caja de herramientas de la DIAN, que contiene el mismo PDF:
  https://www.dian.gov.co/impuestos/factura-electronica/Documents/Caja_de_herramientas_Documento_Soporte_Validacion_Previa.zip).
Cada fila lleva a su izquierda un filete vertical de la altura de la fila, que define su banda. Una fila sin ID es la
continuación (salto de página) de la anterior. Requiere ``pdfplumber`` solo para regenerar; el simulador lee los JSON.
"""
from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pdfplumber

PAGES = (45, 215)                    # numerales 8.1 a 10.4 (el 8.3-8.5 y el 9 no traen tablas de 12 o 7 columnas)
OUT = Path(__file__).resolve().parent.parent / "sandbox" / "official"
ID_RE = re.compile(r"^[A-Z]{2,4}\d{2,3}[a-z]{0,2}$")
FIELD_COLS = ["id", "ns", "name", "desc", "type", "fmt", "size", "parent", "occ", "remarks", "version", "xpath"]
RULE_COLS = ["id", "effect", "element", "rule", "message", "version", "xpath"]
NO_SPACE = {"id", "ns", "name", "parent", "xpath", "occ", "type", "fmt", "size", "version", "effect", "element"}


def _edges(table, gap=10):
    merged: list[float] = []
    for x in sorted({round(c[0], 1) for c in table.cells}):
        if not merged or x - merged[-1] > gap:
            merged.append(x)
    return merged


def _text(chars, joined: bool) -> str:
    """Texto de una celda a partir de sus caracteres. El PDF (Word) termina cada línea con un espacio: la línea que no lo trae y
    acaba en un fragmento largo de ruta o URN se partió a mitad de palabra, y se pega a la siguiente sin espacio."""
    lines: list[list[dict]] = []
    last = None
    for c in sorted(chars, key=lambda c: (c["top"], c["x0"])):
        if last is None or c["top"] - last > 2.5:
            lines.append([])
        lines[-1].append(c)
        last = c["top"]
    text = ""
    for line in lines:
        line_text = "".join(c["text"] for c in sorted(line, key=lambda c: c["x0"]))
        token = line_text.rsplit(" ", 1)[-1]
        mid_word = not line_text.endswith(" ") and ((len(token) >= 10 and re.search(r"[/:#._-]", token)) or token.endswith("/"))
        text += line_text if joined or mid_word or line_text.endswith(" ") else line_text + " "
    return re.sub(r"\s+", "" if joined else " ", text).strip()


def _rows(page, cols):
    """Filas de las tablas de la página con ``len(cols)`` columnas (la DIAN dibuja además un borde delgado a la derecha)."""
    rows = []
    for table in page.find_tables():
        edges = _edges(table)
        if len(edges) not in (len(cols), len(cols) + 1):
            continue
        edges = edges[:len(cols)] + [page.width]
        # cada fila lleva a la izquierda un filete vertical de la altura de la fila (las celdas sin relleno no tienen rectángulo propio)
        bands = sorted((r["top"], r["bottom"]) for r in page.rects
                       if edges[0] - 1.5 <= r["x0"] <= edges[0] + 0.5 and r["x1"] - r["x0"] < 1.2 and r["bottom"] - r["top"] > 3
                       and table.bbox[1] - 1 <= r["top"] and r["bottom"] <= table.bbox[3] + 1)
        for top, bottom in bands:
            grouped: dict[str, list] = {c: [] for c in cols}
            for ch in page.chars:
                if top - 0.5 <= (ch["top"] + ch["bottom"]) / 2 <= bottom + 0.5 and edges[0] - 1 <= ch["x0"]:
                    grouped[cols[max(i for i, s in enumerate(edges[:-1]) if ch["x0"] >= s - 1.5)]].append(ch)
            row = {name: _text(cs, name in NO_SPACE) for name, cs in grouped.items()}
            row["page"] = page.page_number
            rows.append(row)
    return rows


def _collect(pdf, cols):
    out: list[dict] = []
    for n in range(PAGES[0], PAGES[1] + 1):
        for row in _rows(pdf.pages[n - 1], cols):
            if ID_RE.match(row["id"]):
                out.append(row)
            elif not row["id"] and out:                                   # continuación de la fila anterior en la página siguiente
                for k, v in row.items():
                    if k not in ("id", "page") and v:
                        out[-1][k] = (out[-1][k] + ("" if k in NO_SPACE else " ") + v).strip()
    return out


def _doc(row: dict) -> str:
    """Instrumento al que aplica: DS (Invoice 05), NAS (CreditNote 95), FIRMA (ds:Signature) o «?» (regla general)."""
    by_id = {"DS": "DS", "NS": "NAS", "DC": "FIRMA"}.get(row["id"][:2])
    by_path = {"Invoice": "DS", "CreditNote": "NAS"}.get(row["xpath"].lstrip("/").split("/")[0])
    return by_id or by_path or "?"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


#: lista del anexo -> (archivo genericode, columna del valor; «name» guarda código -> nombre, para las listas cuyo nombre se compara)
LISTS = {"municipio": "Municipio-2.1.gc", "departamento": "Departamentos-2.1.gc", "pais": "Paises-2.1.gc", "moneda": "TipoMoneda-2.1.gc",
         "unidad": "UnidadesMedida-2.1.gc", "idioma": "LanguageCode-2.1.gc", "medio_pago": "MediosPago-2.1.gc",
         "tarifa_iva": "TarifaImpuestoIVA-2.1.gc", "tarifa_reteiva": "TarifaImpuestoReteIVA-2.1.gc",
         "tarifa_reterenta": "TarifaImpuestoReteRenta-2.1.gc", "responsabilidad": "TipoResponsabilidad-2.1.gc",
         "concepto_ajuste": "ConceptoNotaAjuste-2.1.gc", "tipo_id": "TipoIdFiscal-2.1.gc", "forma_pago": "FormasPago-2.1.gc",
         "forma_generacion": "FormaGeneraci_nTransmision.gc", "tipo_impuesto": "TipoImpuesto-2.1.gc", "ambiente": "TipoAmbiente-2.1.gc",
         "tipo_documento": "TipoDocumento-2.1.gc", "codigo_postal": "CodigoPostal-2.1.gc", "tipo_operacion": "TipoOperacion-2.1.gc", "tipo_organizacion": "TipoOrganizacion-2.1.gc",
         "algoritmo": "AlgoritmoCUDS-2.1.gc"}
NAMED = {"forma_generacion", "tipo_impuesto"}


def _lists(directory: Path) -> dict:
    out: dict = {}
    for key, name in LISTS.items():
        rows = []
        for row in ET.parse(directory / name).getroot().iter("Row"):
            cells = {v.get("ColumnRef"): (v.findtext("SimpleValue") or "").strip() for v in row.iter("Value")}
            rows.append(cells)
        if key in NAMED:
            out[key] = {r["code"]: r["name"] for r in rows}
        else:
            out[key] = sorted({r["code"] for r in rows}, key=lambda c: (len(c), c)) if key != "idioma" else sorted({r["code"].lower() for r in rows})
    return out


def main(pdf_path: str, lists_dir: str) -> None:
    pdf = pdfplumber.open(pdf_path)
    fields = [f for f in _collect(pdf, FIELD_COLS) if f["id"][:2] in ("DS", "NS", "DC")]      # sin las tablas de ApplicationResponse (AAH/AAI)
    rules = _collect(pdf, RULE_COLS)
    for f in fields:
        f["remarks"], f["desc"] = _clean(f["remarks"]), _clean(f["desc"])
        f["doc"] = _doc(f)
    by_id: dict[str, dict] = {}
    dup = 0
    for r in rules:
        r["message"], r["rule"] = _clean(r["message"]), _clean(r["rule"])
        r["doc"] = _doc(r)                                               # «effect» vacío: así viene en el PDF (DC34, DC36)
        if r["id"] in by_id:
            dup += 1
            continue
        by_id[r["id"]] = r
    meta = {"documento": "Anexo Técnico de documento soporte en adquisiciones efectuadas a sujetos no obligados a expedir factura de venta o "
                         "documento equivalente", "version": "1.1", "resolucion": "000167 del 30 de diciembre de 2021",
            "url": "https://www.dian.gov.co/impuestos/factura-electronica/Documents/Anexo-Tecnico-Documento-Soporte-No-Obligados.pdf"}
    OUT.mkdir(exist_ok=True)
    (OUT / "support_fields.json").write_text(json.dumps(fields, ensure_ascii=False, indent=0), encoding="utf-8")
    payload = {"_fuente": meta, "_listas": _lists(Path(lists_dir)), **by_id}
    (OUT / "support_rules.json").write_text(json.dumps(payload, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{len(fields)} campos, {len(by_id)} reglas ({sum(1 for r in by_id.values() if r['effect'] == 'R')} de rechazo), {dup} IDs repetidos")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
