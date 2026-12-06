"""Reglas ZA/ZB del anexo (numerales 8.8.1 y 8.8.2): tamaño, codificación, caracteres de edición, prefijos y esquema XML."""
from __future__ import annotations

import re
from functools import lru_cache

from lxml import etree

from . import HERE, finding

MAX_BYTES = 500 * 1024                      # ZA01
#: Prefijos obligatorios (numeral 5.3.1 del anexo, columna NS). ZB04: «XML no cumple con las personalizaciones de UBL-DIAN».
PREFIXES = {
    "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2": "cbc",
    "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2": "cac",
    "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2": "ext",
    "dian:gov:co:facturaelectronica:Structures-2-1": "sts",
    "http://www.w3.org/2000/09/xmldsig#": "ds",
    "http://uri.etsi.org/01903/v1.3.2#": "xades",
    "http://uri.etsi.org/01903/v1.4.1#": "xades141",
}
ROOT_XSD = {name: f"UBL-{name}-2.1.xsd" for name in ("Invoice", "CreditNote", "DebitNote", "ApplicationResponse", "AttachedDocument")}
_EDITING = re.compile(rb">[ \t]*[\r\n\t][ \t\r\n]*<")      # saltos de línea o tabulaciones entre dos etiquetas
_DECLARED = re.compile(rb"^(?:\xef\xbb\xbf)?\s*<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']+)[\"']", re.I)


@lru_cache(maxsize=None)
def schema_for(root_name: str):
    name = ROOT_XSD.get(root_name)
    if not name:
        return None
    return etree.XMLSchema(etree.parse(str(HERE / "xsd" / "maindoc" / name)))


def check_package(xml: bytes) -> list:
    """Lo que se ve en los bytes del archivo, antes de interpretarlo: ZA01, ZB03 y ZB02."""
    out = []
    if len(xml) > MAX_BYTES:
        out.append(finding("ZA01", f"{len(xml) // 1024} KB"))
    declared = _DECLARED.match(xml)
    if declared and declared.group(1).decode("ascii", "replace").lower().replace("_", "-") not in ("utf-8", "utf8"):
        out.append(finding("ZB03", declared.group(1).decode("ascii", "replace")))
    body = xml.split(b"?>", 1)[1] if xml.lstrip(b"\xef\xbb\xbf").startswith(b"<?xml") else xml     # el salto tras la declaración es normal
    if xml[:3] != b"\xef\xbb\xbf" and xml[:1].isspace() or xml[-1:].isspace() or _EDITING.search(body):
        out.append(finding("ZB02", "hay saltos de línea, tabulaciones o espacios fuera de las etiquetas"))
    return out


def check_schema(root) -> list:
    """ZB01 (esquema UBL 2.1 oficial) y ZB04 (prefijos de namespaces)."""
    out = []
    schema = schema_for(etree.QName(root).localname)
    if schema is not None and not schema.validate(root.getroottree()):
        errors = [f"línea {e.line}: {e.message}" for e in schema.error_log][:5]
        out.append(finding("ZB01", " | ".join(errors)))
    wrong = {}
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        ns = etree.QName(el).namespace
        if ns in PREFIXES and el.prefix != PREFIXES[ns]:
            wrong[ns] = el.prefix
    if wrong:
        out.append(finding("ZB04", "; ".join(f"{PREFIXES[ns]} usado como «{pref}»" for ns, pref in wrong.items())))
    return out
