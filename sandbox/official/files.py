"""Nombre del XML y del ZIP (anexo 1.9, numerales 6.5.7 y 6.5.8) y cantidad de documentos por ZIP (numerales 7.8 a 7.10).

El anexo no publica un código de regla para estas comprobaciones («en caso contrario el resultado de la operación será RECHAZO»),
así que se informan con códigos del simulador (``SBX-FILE-*``, ``SBX-ZIP-*``).
"""
from __future__ import annotations

import re

#: Prefijo del nombre del XML por tipo de documento: factura (fv), notas (nc, nd), evento (ar), contenedor (ad) en el anexo de factura;
#: documento soporte (ds) y su ajuste (nas) en el del documento soporte; nómina individual (nie) y de ajuste (niae) en el de nómina.
PREFIX = {"invoice": "fv", "credit_note": "nc", "debit_note": "nd", "event": "ar", "attached_document": "ad",
          "support_document": "ds", "support_adjustment": "nas", "payroll": "nie", "payroll_adjustment": "niae"}
TAIL = r"(?P<nit>\d{10})(?P<provider>\d{3})(?P<year>\d{2})(?P<seq>[0-9a-fA-F]{8})"
ZIP_NAME = re.compile(rf"^z{TAIL}\.zip$")
MAX_ASYNC_DOCUMENTS = 50          # «la cantidad de documentos electrónicos será inferior a 51»


def _finding(code: str, message: str, detail: str = ""):
    from ..ubl import Finding
    return Finding(code, message, "error", detail)


def zip_name_findings(zip_name: str) -> list:
    m = ZIP_NAME.match(zip_name or "")
    if not m:
        return [_finding("SBX-FILE-001", "El nombre del archivo ZIP no cumple la nomenclatura «z + NIT de 10 dígitos + código del proveedor de 3 + año de 2 + "
                         "consecutivo hexadecimal de 8» (anexo 6.5.8).", f"recibido: «{zip_name}»")]
    return [_finding("SBX-FILE-004", "El consecutivo del archivo ZIP debe estar entre 00000001 y FFFFFFFF.", zip_name)] if int(m["seq"], 16) == 0 else []


def xml_name_findings(xml_name: str, kind: str, issuer_nit: str) -> list:
    prefix = PREFIX.get(kind)
    if prefix is None:
        return []
    m = re.match(rf"^{prefix}{TAIL}\.xml$", xml_name or "")
    if not m:
        return [_finding("SBX-FILE-002", f"El nombre del XML de este documento debe ser «{prefix} + NIT de 10 dígitos + código del proveedor de 3 + año de 2 + "
                         "consecutivo hexadecimal de 8» (anexo 6.5.7).", f"recibido: «{xml_name}»")]
    out = []
    if issuer_nit and m["nit"] != re.sub(r"\D", "", issuer_nit).zfill(10)[-10:]:
        out.append(_finding("SBX-FILE-003", "El NIT del nombre del archivo no es el del emisor del documento.", f"nombre: {m['nit']}; emisor: {issuer_nit}"))
    if int(m["seq"], 16) == 0:
        out.append(_finding("SBX-FILE-004", "El consecutivo del archivo debe estar entre 00000001 y FFFFFFFF.", xml_name))
    return out


def zip_count_findings(count: int, sync: bool) -> list:
    """Cantidad de documentos del ZIP (numerales 7.8 a 7.10): vacío no se acepta; el servicio síncrono recibe uno y los asíncronos menos de 51."""
    if count == 0:
        return [_finding("SBX-ZIP-003", "El archivo ZIP no contiene ningún XML.")]
    if sync and count > 1:
        return [_finding("SBX-ZIP-001", f"El servicio síncrono recibe un único documento por ZIP; este trae {count}.")]
    if not sync and count > MAX_ASYNC_DOCUMENTS:
        return [_finding("SBX-ZIP-002", f"El ZIP trae {count} documentos; el máximo por envío es {MAX_ASYNC_DOCUMENTS}.")]
    return []
