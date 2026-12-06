#!/usr/bin/env python3
"""Genera docs/COBERTURA_FACTURA.md: qué reglas de factura (F), nota crédito (C) y nota débito (D) implementa sandbox/official/invoice.py.

    python tools/coverage.py

Cruza ``rules.json`` con el registro ``IMPLEMENTED``/``PARTIAL`` de invoice.py. Los motivos de lo no implementado se deducen del texto de la regla
y de las observaciones del campo (``fields.json``); donde no hay un impedimento visible se dice «pendiente», no se inventa un motivo.
"""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sandbox.official import fields, invoice, rules  # noqa: E402

OUT = ROOT / "docs" / "COBERTURA_FACTURA.md"
GENERAL = ("CTG01", "VLR01", "CDG01", "RUT01")
DOC_NAME = {"F": "Factura", "C": "Nota crédito", "D": "Nota débito"}

#: (motivo, patrón sobre texto de la regla + mensaje + observaciones del campo). El primero que coincide gana.
REASONS = [
    ("tabla fuera del anexo: el numeral 13 con las listas de códigos está en la caja de herramientas de la DIAN (xlsx), no en el PDF 1.9",
     r"\blista\b|\btabla\b|ISO ?\d|13\.\d|[Vv]alores posibles|columna .?C[óo]digo"),
    ("depende de datos de la DIAN (RUT, rangos de numeración vigentes, software habilitado, existencia de documentos)",
     r"RUT\b|registrad[oa] en|autorizad[oa]|habilitad|no existe|vigente|contribuyente|activo en|corresponde al registrado"),
    ("sector, operación o modalidad particular (mandatos, transporte, salud, consorcio, divisas, exportación, AIU) sin ejemplo ni fórmula completos",
     r"[Mm]andat|[Tt]ransport|[Ss]alud|[Cc]onsorcio|[Uu]ni[óo]n temporal|[Dd]ivisas|[Cc]ambiari|[Ee]xportaci|[Ii]nternacional|AIU|remesa"),
]
DEFAULT = "pendiente: sin impedimento conocido, no se alcanzó en esta entrega"
GARBLED = re.compile(r"(?:\b\w ){5,}")


def scope(rid: str) -> bool:
    return rid in GENERAL or bool(re.fullmatch(r"[FCD][A-Z]{2}\d+[a-z]?", rid))


def doc_of(rid: str) -> str:
    return "*" if rid in GENERAL else rid[0]


def reason(rid: str, by_field: dict) -> str:
    base = rid if rid in GENERAL else rid[1:]
    text = " ".join([rules()[rid]["rule"], rules()[rid]["message"], by_field.get(rid, "")])
    overrides = invoice.NOT_IMPLEMENTED
    if rid in overrides or base in overrides:
        return overrides.get(rid) or overrides[base]
    for why, pattern in REASONS:
        if re.search(pattern, text):
            return why
    return DEFAULT


def main() -> None:
    by_field = {}
    for f in fields():
        by_field.setdefault(f["id"], f["remarks"])
    impl: dict[str, str] = {}                            # id -> base
    for base in invoice.IMPLEMENTED:
        for rid in invoice.all_ids(base):
            impl[rid] = base
    universe = {rid: r for rid, r in rules().items() if scope(rid)}
    stats = Counter()
    for rid, r in universe.items():
        stats[(doc_of(rid), r["effect"], rid in impl)] += 1
    lines = ["# Cobertura de las reglas de factura, nota crédito y nota débito", "",
             "Generado por `tools/coverage.py` desde `sandbox/official/rules.json` (anexo técnico 1.9, Resolución 000165 de 2023) y el registro de "
             "`sandbox/official/invoice.py`. No editar a mano.", "",
             "Identificadores: `F*` factura, `C*` nota crédito, `D*` nota débito; `CTG01`, `VLR01`, `CDG01` y `RUT01` son generales. "
             "Las reglas `DC*`, `Z*` y la numeración de eventos (`A*`, `LGC*`) las cubren otros módulos.", "",
             "## Resumen", "", "| Documento | Efecto | Reglas | Implementadas | No implementadas |", "|---|---|---:|---:|---:|"]
    for d in ("F", "C", "D", "*"):
        for eff, label in (("R", "Rechazo"), ("N", "Notificación")):
            yes, no = stats[(d, eff, True)], stats[(d, eff, False)]
            if yes + no:
                lines.append(f"| {DOC_NAME.get(d, 'General')} | {label} | {yes + no} | {yes} | {no} |")
    total = Counter()
    for (d, eff, ok), n in stats.items():
        total[(eff, ok)] += n
    lines += ["", f"Total: {total[('R', True)] + total[('R', False)]} reglas de rechazo (R), {total[('R', True)]} implementadas; "
              f"{total[('N', True)] + total[('N', False)]} de notificación (N), {total[('N', True)]} implementadas.", "",
              "## Lo que el anexo 1.9 ya no trae", "",
              "Las listas de códigos (moneda, país, departamento, municipio, unidades, tributos, tipos de documento, formas y medios de pago, "
              "conceptos de nota, responsabilidades fiscales…) salieron del anexo y viven en la caja de herramientas de la DIAN. "
              "`sandbox/official/codes.json` solo trae lo escrito en el PDF (ver `_meta.ausentes`). Por eso las reglas «el valor debe estar en la "
              "lista» no se implementan; cuando se cargue la tabla correspondiente en `codes.json` bastará con registrar la regla.", "",
              "## Implementadas", "", "| Regla base | Identificadores | Alcance |", "|---|---|---|"]
    for base in sorted(invoice.IMPLEMENTED):
        ids = invoice.all_ids(base)
        if ids:
            lines.append(f"| `{base}` | {', '.join(ids)} | {invoice.PARTIAL.get(base, 'completa')} |")
    groups: dict[str, list[str]] = defaultdict(list)
    for rid, r in sorted(universe.items()):
        if rid not in impl:
            groups[reason(rid, by_field)].append(f"{rid}({r['effect']})")
    lines += ["", "## No implementadas, por motivo", ""]
    for why, ids in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        lines += [f"### {why} ({len(ids)})", "", ", ".join(ids), ""]
    bad = sorted(rid for rid, r in universe.items() if GARBLED.search(r["message"]))
    lines += ["## Mensajes degradados en rules.json", "",
              f"{len(bad)} reglas de este alcance tienen el mensaje con letras separadas por la extracción del PDF (por ejemplo `DAJ08`). "
              "El simulador los devuelve tal cual están en `rules.json`; hay que mejorar `tools/extract_annex.py` (extracción por celda) para citarlos "
              "verbatim.", "", ", ".join(bad), ""]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"{OUT.relative_to(ROOT)}: {len(impl)} identificadores implementados de {len(universe)}")


if __name__ == "__main__":
    main()
