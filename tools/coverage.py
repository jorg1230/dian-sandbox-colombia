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

from sandbox.official import TRANSPORT_RULES, fields, invoice, payroll, rules, support  # noqa: E402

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
              "Las listas de códigos (moneda, país, municipio, unidades, tributos, formas y medios de pago, responsabilidades fiscales…) salieron del "
              "anexo y viven en la caja de herramientas de la DIAN. `tools/extract_toolbox.py` las copia a `sandbox/official/toolbox.json` y "
              "`sandbox/official/lists.py` las aplica.", "",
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
    matrix({rid: (r["effect"], rid in impl, "" if rid in impl else reason(rid, by_field)) for rid, r in universe.items()})


# --------------------------------------------------------------------------------------------- matriz general (docs/COBERTURA.md)
MATRIX = ROOT / "docs" / "COBERTURA.md"
#: motivos que significan «hace falta un dato que solo tiene la DIAN»
OFFLINE = re.compile(r"datos? de (la )?DIAN|RUT|registro de proveedores|formato 1876|contingencia|d[ií]as h[áa]biles|mandato|autoriza", re.I)
#: series de eventos que dependen del RUT, del registro de la DIAN o de mandatos
EVENT_OFFLINE = ("AAB19b AAB24b AAB24c AAD05b AAD11b AAF01a AAF01b AAF01c AAF01d AAF01e AAG01a AAG01b AAG01c AAG01d AAG01e AAH07 "
                 "LGC06 LGC10 LGC11").split()


def _source_ids(files: str, pattern: str) -> set[str]:
    text = "".join((ROOT / "sandbox" / "official" / f).read_text(encoding="utf-8") for f in files.split())
    return set(re.findall(r'["\'](' + pattern + r')["\']', text))


def _families(invoice_rows: dict) -> list[tuple[str, str, dict]]:
    """(título, fuente, {regla: (efecto, implementada, motivo)}) por anexo."""
    payroll_missing = payroll.not_implemented()
    pay = {rid: (r["effect"], rid not in payroll_missing, payroll_missing.get(rid, "")) for rid, r in payroll.rules().items()}
    why = {s: m for m, ids in support.NOT_IMPLEMENTED.items() for s in ids.split()}
    sup = {}
    for doc in ("DS", "NAS"):
        applied = set(support.applied(doc))
        for rid, r in support.rules().items():
            if r["doc"] != doc or rid.startswith(("DSDC", "NSDC")) or re.match(r"(DS|NS)?DC", rid):
                continue
            suffix = re.sub(r"^(DS|NS|DASJ)", "", rid)
            currency = r["message"].startswith("Remítase a regla") and "15b" in r["message"]
            sup[rid] = (r["effect"], rid in applied or currency, why.get(suffix) or why.get(rid, ""))
    done = _source_ids("events.py", r"AA[A-H]\d+[a-e]?|LGC\d+")
    ev = {rid: (r["effect"], rid in done, "" if rid in done else
                "depende del RUT, del registro o de mandatos de la DIAN, o del calendario de días hábiles" if rid in EVENT_OFFLINE
                else "pendiente") for rid, r in rules().items() if re.fullmatch(r"(AA[A-H]|LGC)\d+[a-z]?", rid)}
    done = _source_ids("xades.py", r"DC\d+")
    sign = {rid: (r["effect"], rid in done, "" if rid in done else "pendiente") for rid, r in rules().items() if re.fullmatch(r"DC\d+", rid)}
    done = _source_ids("transport.py certs.py wss.py files.py xades.py", r"Z[A-E]\d\d")
    z = {rid: (e, rid in done, "" if rid in done else "requiere la CRL, la ONAC o el RUT") for rid, (e, _m) in TRANSPORT_RULES.items()}
    return [("Factura de venta, nota crédito y nota débito", "Anexo técnico 1.9 (Res. 000165/2023) y su caja de herramientas", invoice_rows),
            ("Documento soporte y nota de ajuste", "Anexo técnico DS 1.1 (Res. 000167/2021)", sup),
            ("Nómina electrónica y nota de ajuste (103)", "Anexo técnico 1.0 (Res. 000013/2021) y XSD 1.0.6", pay),
            ("Eventos RADIAN (ApplicationResponse)", "Anexo técnico 1.9, series AA* y LGC*", ev),
            ("Firma XAdES-EPES", "Anexo técnico 1.9, serie DC", sign),
            ("Transporte, esquema XSD, certificados", "Anexo técnico 1.9, numeral 8.8, serie Z", z)]


def matrix(invoice_rows: dict) -> None:
    head = MATRIX.read_text(encoding="utf-8").split("<!-- generado -->")[0]
    lines = ["<!-- generado -->", "", "## Matriz por anexo (generada por `python tools/coverage.py`; no editar de aquí en adelante)", "",
             "Se cuentan códigos de regla. «No verificable» = necesita un dato que solo tiene la DIAN. «Falta» = incluye las ambiguas y las de "
             "sectores sin ejemplo.", "", "| Anexo | Efecto | Reglas | Implementadas | No verificables sin la DIAN | Faltan |",
             "|---|---|---:|---:|---:|---:|"]
    detail = []
    total = Counter()
    for title, source, rows in _families(invoice_rows):
        groups: dict[str, list[str]] = defaultdict(list)
        for rid, (effect, done, why) in sorted(rows.items()):
            state = "ok" if done else "offline" if OFFLINE.search(why) else "falta"
            groups[state].append(f"{rid}({effect})")
        for eff, label in (("R", "Rechazo"), ("N", "Notificación")):
            n = {k: sum(x.endswith(f"({eff})") for x in groups[k]) for k in ("ok", "offline", "falta")}
            if sum(n.values()):
                lines.append(f"| {title} | {label} | {sum(n.values())} | {n['ok']} | {n['offline']} | {n['falta']} |")
                total.update({(eff, k): v for k, v in n.items()})
        detail += ["", f"### {title}", "", f"Fuente: {source}."]
        for state, label in (("ok", "Implementadas"), ("offline", "No verificables sin la DIAN"), ("falta", "Faltan")):
            if groups[state]:
                detail += ["", f"**{label} ({len(groups[state])}):** " + ", ".join(groups[state])]
    for eff, label in (("R", "Rechazo"), ("N", "Notificación")):
        lines.append(f"| **Total** | {label} | {sum(total[(eff, k)] for k in ('ok', 'offline', 'falta'))} | {total[(eff, 'ok')]} | "
                     f"{total[(eff, 'offline')]} | {total[(eff, 'falta')]} |")
    MATRIX.write_text(head + "\n".join(lines + detail) + "\n", encoding="utf-8")
    print("\n".join(l for l in lines if l.startswith("|")))


if __name__ == "__main__":
    main()
