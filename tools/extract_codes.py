#!/usr/bin/env python3
"""Genera sandbox/official/codes.json con las tablas de códigos que el Anexo Técnico 1.9 trae EN EL PDF.

    python tools/extract_codes.py ruta/Anexo-Tecnico-Factura-Electronica-de-Venta-vr-1-9.pdf

Salida: {"<número> <nombre de la tabla>": {código: nombre}, ..., "_meta": {...}}.

IMPORTANTE: el numeral 13 del anexo 1.9 ya no contiene casi ninguna tabla. Moneda, país, departamento, municipio, unidades de medida,
tributos, tipos de documento, formas y medios de pago, conceptos de nota, responsabilidades fiscales, etc. se «sacaron del anexo técnico»
(control de cambios 1.8, numeral 16) y viven en la caja de herramientas de la DIAN, en archivos Excel. Aquí solo se copia lo que sí está
escrito en el PDF; lo demás se lista en ``_meta.ausentes`` (con el número de tabla que cita el anexo) para que se sepa qué falta.
Las tablas de ``_meta.parciales`` están incompletas: sirven de referencia, no para decidir que un código «no está en la lista».
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pdfplumber

OUT = Path(__file__).resolve().parent.parent / "sandbox" / "official" / "codes.json"
RULES = OUT.parent / "rules.json"
SUPPLEMENT_13 = range(683, 696)         # numeral 13 (Suplemento D)
SECTORS = (730, 731)                    # numeral 18.2 (transporte de carga)
CUFE_PAGE = 683


def _text(pdf, n: int) -> str:
    return pdf.pages[n - 1].extract_text() or ""


def _rows(text: str, start: str, end: str, row: re.Pattern) -> dict[str, str]:
    """Filas ``código nombre`` entre dos marcas del texto de una página."""
    body = text.split(start, 1)[1].split(end, 1)[0]
    out = {}
    for line in body.splitlines():
        m = row.match(line.strip())
        if m:
            out[m.group(1)] = re.sub(r"\s*\*+$", "", m.group(2)).strip()
    return out


def main(pdf_path: str) -> None:
    pdf = pdfplumber.open(pdf_path)
    tables: dict[str, dict[str, str]] = {}
    meta: dict = {"fuente": "Anexo Técnico de Factura Electrónica de Venta 1.9 (Resolución 000165 de 2023), solo lo escrito en el PDF",
                  "parciales": [], "ausentes": {}}

    # 13.1.1: los valores solo aparecen en el mensaje oficial de FAD04 «(1= Producción; 2= Prueba)» (ya extraído en rules.json)
    rules = json.loads(RULES.read_text(encoding="utf-8"))
    env = re.search(r"\(\s*1\s*=\s*(\w+);\s*2\s*=\s*(\w+)\s*\)", rules["FAD04"]["message"])
    if env:
        tables["13.1.1 Ambiente de Destino del Documento"] = {"1": env.group(1), "2": env.group(2)}

    cufe = _text(pdf, CUFE_PAGE)
    for num, title, marker in (("13.2.2", "Algoritmo de CUFE", "Algoritmo de CUFE"), ("13.2.3", "Algoritmo de CUDE", "Algoritmo de CUDE")):
        m = re.search(marker + r".*?\n.*?\nCódigo\n(\S+)", cufe)
        if m:
            tables[f"{num} {title}"] = {m.group(1): title}

    sector = "\n".join(_text(pdf, n) for n in SECTORS)
    ops = _rows(sector, "Código Valor", "(*) Valor por default", re.compile(r"^(\d{2})\s+(.+)$"))
    if ops:
        tables["13.1.5.1 Tipos de operación"] = ops
        meta["parciales"].append("13.1.5.1 Tipos de operación")     # solo los que menciona el numeral 18.2 (transporte); faltan 13, 15, 16, 20…
    reg = _rows(sector, "Código Significado", "13.5.2", re.compile(r"^(\d)\s+(.+)$"))
    if reg:
        tables["13.5.1 Registro Transporte"] = reg
    units = dict(re.findall(r"•\s*([A-Z]{3}):\s*(\w+)", sector.split("Unidad de medida:", 1)[-1].split("5) Valor flete", 1)[0]))
    if units:
        tables["18.2 Unidades de la remesa de transporte"] = units
        meta["parciales"].append("18.2 Unidades de la remesa de transporte")    # subconjunto de 13.3.6

    # tablas que el anexo cita pero no trae: «La tabla 13.x.y Nombre, se encuentra en la Caja de Herramientas»
    body = " ".join(_text(pdf, n) for n in SUPPLEMENT_13)
    body = re.sub(r"\s+", " ", body)
    for num, name in re.findall(r"[Ll]a tabla (?:de )?(\d+(?:\.\d+)+)\.?\s+(.+?),?\s+se encuentra", body):
        meta["ausentes"].setdefault(num, re.sub(r"\s+", " ", name).strip(" ,"))

    tables["_meta"] = meta
    OUT.write_text(json.dumps(tables, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(tables) - 1} tablas en el PDF, {len(meta['ausentes'])} tablas que el anexo remite a la caja de herramientas")


if __name__ == "__main__":
    main(sys.argv[1])
