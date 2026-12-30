#!/usr/bin/env python3
"""Genera sandbox/official/toolbox.json con las listas de códigos de la caja de herramientas de la DIAN (factura de venta, anexo 1.9).

    curl -O https://www.dian.gov.co/impuestos/factura-electronica/Documents/Caja-de-herramientas-FE_V19_v2026.zip
    unzip Caja-de-herramientas-FE_V19_v2026.zip -d caja
    pip install openpyxl
    python tools/extract_toolbox.py "caja/Caja de herramientas FE - V1.9 - (v2026-2)"

Salida: {lista: {código: [nombres admitidos]}}. Manda el Excel de «Tablas referenciadas» (el anexo remite a él); los .gc, más antiguos,
solo completan las listas geográficas, de unidades y de medios de pago, donde el Excel viene recortado o a dos columnas.
La caja de herramientas no se versiona: solo los códigos.
"""
from __future__ import annotations

import json
import re
import sys
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

import openpyxl

OUT = Path(__file__).resolve().parent.parent / "sandbox" / "official" / "toolbox.json"

#: lista -> (prefijo del Excel, patrón del código, prefijos de los .gc que la completan, relleno con ceros)
LISTS = {
    "tipo_id": ("13.2.1 ", r"\d{2}", (), 0),
    "tributos": ("13.2.2 ", r"\d{2}|ZZ", (), 0),
    "organizacion": ("13.2.3.", r"\d", (), 0),
    "concepto_nc": ("13.2.4 ", r"\d", (), 0),
    "concepto_nd": ("13.2.5.", r"\d", (), 0),
    "responsabilidades": ("13.2.6.1 ", r"O-\d\d|R-99-PN", (), 0),
    "tributo_adquiriente": ("13.2.6.2.", r"\d\d|Z[AZ]", (), 0),
    "operacion_F": ("13.1.5.1 Tipos", r"\d\d", ("TipoOperacionF",), 0),
    "operacion_salud": ("13.1.5.1.1", r"SS-[A-Za-z0-9-]+", (), 0),
    "operacion_C": ("13.1.5.2.", r"\d\d", ("TipoOperacionNC",), 0),
    "operacion_D": ("13.1.5.3.", r"\d\d", ("TipoOperacionND",), 0),
    "moneda": ("13.3.3 ", r"[A-Z]{3}", ("TipoMoneda",), 0),
    "formas_pago": ("13.3.4.1.", r"\d", (), 0),
    "medios_pago": ("13.3.4.2 ", r"\d{1,2}|ZZZ", ("MediosPago",), 0),
    "unidades": ("13.3.6 ", r"[A-Z0-9]{1,3}", ("UnidadesMedida",), 0),
    "incoterms": ("13.3.7 ", r"[A-Z]{3}", ("TipoEntrega",), 0),
    "precio_referencia": ("13.3.10.", r"\d{1,2}", ("CodigoPrecioReferencia",), 0),
    "paises": ("13.4.1 ", r"[A-Z]{2}", ("Paises",), 0),
    "departamentos": ("13.4.2 ", r"\d{1,2}", ("Departamentos",), 2),
    "municipios": ("13.4.3 ", r"\d{5}", ("Municipio",), 0),
    "postales": ("13.4.4 ", r"\d{6}", ("CodigoPostal",), 0),
}


def _add(table: dict, code: str, name: str, pad: int) -> None:
    names = table.setdefault(code.zfill(pad) if pad else code, [])
    if name and name not in names:
        names.append(name)


def from_xlsx(path: Path, pattern: str, pad: int, table: dict) -> None:
    for sheet in openpyxl.load_workbook(path, read_only=True, data_only=True):
        for row in sheet.iter_rows(values_only=True):
            cells = [str(c).strip().rstrip("*").strip() if str(c).startswith("ZZ") else str(c).strip() for c in row if c not in (None, "")]
            for i, cell in enumerate(cells):                # las tablas a dos columnas repiten código y nombre en la misma fila
                if re.fullmatch(pattern, cell):
                    rest = cells[i + 1:i + 4]
                    if rest and rest[0] == cell[:2] and len(cell) == 5:
                        continue
                    name = next((c for c in rest if not re.fullmatch(r"[\d.]+|[A-Z]{2,3}", c)), "")
                    if path.name.startswith(("13.3.3", "13.4.1", "13.4.4")):       # solo la primera columna es el código
                        if path.name.startswith("13.4.1"):
                            if i != 2:
                                continue
                            name = cells[0]
                        elif path.name.startswith("13.4.4"):
                            if i != len(cells) - 1:
                                continue
                            name = ""
                        elif i != 0:
                            continue
                    if path.name.startswith("13.4.3") and len(rest) > 1:               # departamento, municipio
                        name = rest[1]
                    if path.name.startswith(("13.2.2 ", "13.2.6.2.")):                  # la columna «Nombre» (IVA, INC…)
                        name = rest[0] if rest else ""
                    _add(table, cell, name, pad)


def from_gc(path: Path, pad: int, table: dict) -> None:
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        print(f"  {path.name}: XML inválido en la caja de herramientas, se omite ({exc})")
        return
    for row in root.iter():
        if row.tag.split("}")[-1] == "Row":
            values = [(v.findtext("{*}SimpleValue") or "").strip() for v in row]
            if values and values[0]:
                _add(table, values[0], values[1] if len(values) > 1 else "", pad)


def main(toolbox: str) -> None:
    warnings.filterwarnings("ignore")
    root = Path(toolbox)
    tables_dir = next(root.glob("Anexo t*/Tablas referenciadas"))
    out = {}
    for name, (prefix, pattern, gcs, pad) in LISTS.items():
        table: dict = {}
        for path in tables_dir.glob("*.xlsx"):
            if path.name.startswith(prefix):
                from_xlsx(path, pattern, pad, table)
        for gc in gcs:
            for path in (root / "Listas de valores").glob(gc + "*.gc"):
                from_gc(path, pad, table)
        if not table:
            raise SystemExit(f"lista vacía: {name}")
        out[name] = dict(sorted(table.items()))
        print(f"{name}: {len(table)}")
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
