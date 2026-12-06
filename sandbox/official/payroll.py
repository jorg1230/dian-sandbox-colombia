"""Reglas oficiales de la nómina electrónica (Anexo Técnico del Documento Soporte de Pago de Nómina Electrónica, versión 1.0).

Los datos de ``payroll_fields.json`` (numeral 3 y listas de los numerales 5.x) y ``payroll_rules.json`` (numeral 6) salen del PDF con
``tools/extract_payroll.py``; el esquema es el XSD 1.0.6 de la caja de herramientas de la DIAN. Cada hallazgo lleva el código y el mensaje
oficiales y se informa como la DIAN: ``Regla: NIE047, Rechazo: Debe ir el Segundo Apellido del trabajador``.

Qué aplica ``check``:
  * ZB01: validación contra el XSD de NominaIndividual / NominaIndividualDeAjuste.
  * Una regla por campo (ID del anexo): presencia (ocurrencia mínima), cardinalidad máxima, formato (fecha, hora, booleano, numérico),
    tamaño explícito ``x-y``, lista de códigos (tablas 5.x) y literales. El efecto (R/N) es el de la tabla del numeral 6.
  * VLR01 (valores positivos), NIE901 (espacios de nombres), NIE001 (UBLExtensions con ds:Signature), el CUNE (8.1), el SoftwareSC (8.2),
    el QR (13.1), Numero = Prefijo + Consecutivo, TipoXML según el documento, TipoNota según Reemplazar/Eliminar, TiempoLaborado >= 1,
    porcentaje de la hora extra o recargo según la tabla 5.5.5 y los totales (NIE187, NIE188, NIE189, con la tolerancia de ±2.00 del 1.1.1.1).
Reglas sin aplicar, con su motivo, en ``not_implemented()``: las que necesitan el historial de documentos o el registro de emisores
(``NOT_IMPLEMENTED``) y las de campos opcionales de texto libre (no hay nada que comprobar). Además, a propósito y porque el anexo no las
define de forma inequívoca, no se rechaza: un atributo obligatorio vacío (``SegundoApellido=""``), DV distinto del que da el NIT, orden entre
fechas, municipio fuera del departamento, TipoMoneda distinto de COP (o su TRM), el valor exacto de TiempoLaborado (solo >= 1), la zona
horaria de HoraGen y cómo entra el Redondeo en los totales (se acepta que explique la diferencia). Erratas del anexo que se toleran:
``OtroConceptos`` y ``@FechaFIn`` en el XPath, y tamaños evidentemente mal copiados (DV, nombres, país).
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from functools import lru_cache

from lxml import etree

from . import HERE, finding, make
from .. import habilitacion as hab

EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
DS = "http://www.w3.org/2000/09/xmldsig#"
NS_OF = {"NominaIndividual": "dian:gov:co:facturaelectronica:NominaIndividual",
         "NominaIndividualDeAjuste": "dian:gov:co:facturaelectronica:NominaIndividualDeAjuste"}
XSD_OF = {"NominaIndividual": "NominaIndividualElectronicaXSDV1.0.6.xsd",
          "NominaIndividualDeAjuste": "NominaIndividualDeAjusteElectronicaXSDV1.0.6.xsd"}
XML_TYPE = {"NominaIndividual": "102", "NominaIndividualDeAjuste": "103"}
VERSION_LITERAL = {"NominaIndividual": "V1.0: Documento Soporte de Pago de Nómina Electrónica",
                   "NominaIndividualDeAjuste": "V1.0: Nota de Ajuste de Documento Soporte de Pago de Nómina Electrónica"}
QR = {"2": "https://catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey=",
      "1": "https://catalogo-vpfe.dian.gov.co/document/searchqr?documentkey="}
#: Erratas del anexo en el XPath de la columna Xpath (el XSD y el XML de ejemplo de la DIAN usan los nombres de la derecha).
XPATH_ERRATA = (("/OtroConceptos/", "/OtrosConceptos/"), ("@FechaFIn", "@FechaFin"))
#: atributo o elemento -> lista de códigos (numerales 5.x) en el campo
LIST_OF = {"Pais": "Pais", "LugarTrabajoPais": "Pais", "DepartamentoEstado": "Departamento", "LugarTrabajoDepartamentoEstado": "Departamento",
           "MunicipioCiudad": "Municipio", "LugarTrabajoMunicipioCiudad": "Municipio", "Idioma": "Idioma", "Ambiente": "Ambiente",
           "TipoXML": "TipoXML", "PeriodoNomina": "PeriodoNomina", "TipoMoneda": "Moneda", "TipoTrabajador": "TipoTrabajador",
           "SubTipoTrabajador": "SubTipoTrabajador", "TipoDocumento": "TipoDocumento", "TipoContrato": "TipoContrato",
           "Forma": "PagoForma", "Metodo": "PagoMetodo", "Tipo": "TipoIncapacidad", "TipoNota": "TipoNota"}
#: elemento de hora extra o recargo -> código de la tabla 5.5.5 (mismo orden y mismo nombre que la tabla)
HOUR_CODE = {"HED": "1", "HEN": "2", "HRN": "3", "HEDDF": "4", "HRDDF": "5", "HENDF": "6", "HRNDF": "7"}
DIGITS_ONLY = {"NIT", "DV", "NumeroDocumento", "Consecutivo"}
NOT_MONEY = {"DiasTrabajados", "Cantidad", "Porcentaje", "PorcentajeSub", "Tipo", "TRM"}
TOLERANCE = Decimal("2.00")                       # numeral 1.1.1.1: los valores monetarios permiten ±2.00

#: Reglas del anexo que este módulo no aplica, con el motivo. Todo el resto de ``payroll_rules.json`` se aplica (ver ``rule_ids``).
NOT_IMPLEMENTED = {
    "90": "requiere el historial de documentos recibidos (número ya transmitido para el trabajador)",
    "92": "requiere el registro de emisores habilitados de la plataforma",
    "NIE199a": "requiere el historial de documentos del trabajador en el mes",
    "NIE204a": "requiere el historial de documentos recibidos (CUNE del documento de la novedad)",
    "NIAE191a": "requiere el historial de documentos recibidos (CUNE del documento a reemplazar)",
    "NIAE216a": "requiere el historial de documentos recibidos (CUNE del documento a eliminar)",
}


# ------------------------------------------------------------------------------------------------ datos
@lru_cache(maxsize=1)
def _fields() -> dict:
    return json.loads((HERE / "payroll_fields.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def rules() -> dict[str, dict]:
    return json.loads((HERE / "payroll_rules.json").read_text(encoding="utf-8"))["rules"]


@lru_cache(maxsize=None)
def _schema(doc: str):
    return etree.XMLSchema(etree.parse(str(HERE / "xsd" / "payroll" / XSD_OF[doc])))


def _fix(xpath: str) -> str:
    for wrong, right in XPATH_ERRATA:
        xpath = xpath.replace(wrong, right)
    return xpath


@lru_cache(maxsize=None)
def _rows(doc: str) -> dict[str, dict]:
    """Filas del numeral 3 del documento por XPath (con las erratas corregidas)."""
    out = {}
    for f in _fields()["fields"]:
        if f["doc"] == doc:
            lo, _, hi = f["occ"].partition("-")
            path = _fix(f["xpath"])
            out[path] = {**f, "path": path, "min": int(lo or 0), "max": None if hi == "N" else int(hi or 1),
                         "parent_path": path.rsplit("/", 1)[0], "step": path.rsplit("/", 1)[1]}
    return out


def _fireable(f: dict) -> bool:
    """La regla del campo puede incumplirse: es obligatorio, es un elemento de una sola ocurrencia o su valor tiene formato."""
    free_text = f["fmt"] == "A" and f["size"] == "" and not _special(f)
    return f["min"] >= 1 or (f["max"] == 1 and not f["step"].startswith("@")) or not free_text and f["type"] != "G"


def not_implemented() -> dict[str, str]:
    """Reglas que ``check`` no aplica, con el motivo: las de ``NOT_IMPLEMENTED`` y las de campos opcionales de texto libre."""
    out = dict(NOT_IMPLEMENTED)
    for doc in NS_OF:
        for f in _rows(doc).values():
            if f["id"] and f["name"] != "UBLExtensions" and not _fireable(f):
                out[f["id"]] = "campo opcional de texto libre sin formato ni tamaño: no hay nada que comprobar"
    return out


def rule_ids() -> set[str]:
    """IDs de ``payroll_rules.json`` que ``check`` aplica."""
    return set(rules()) - set(not_implemented())


def _xp(path: str) -> str:
    out = []
    for seg in path.strip("/").split("/"):
        out.append(seg if seg.startswith("@") or ":" in seg else "n:" + seg)
    return "/" + "/".join(out)


# ------------------------------------------------------------------------------------------------ valores
def _num(value: str):
    try:
        return Decimal(value) if re.fullmatch(r"[+-]?\d+(\.\d+)?", value) else None
    except InvalidOperation:
        return None


def _date(value: str) -> bool:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
    try:
        return bool(m) and bool(date(*map(int, m.groups())))
    except ValueError:
        return False


def _time(value: str, with_zone: bool) -> bool:
    pattern = r"(\d{2}):(\d{2}):(\d{2})[+-](\d{2}):(\d{2})" if with_zone else r"\d{4}-\d{2}-\d{2}T(\d{2}):(\d{2}):(\d{2})"
    m = re.fullmatch(pattern, value)
    if not m or (not with_zone and not _date(value[:10])):
        return False
    h, mi, s = (int(x) for x in m.groups()[:3])
    return h < 24 and mi < 60 and s < 60 and (not with_zone or (int(m.group(4)) <= 14 and int(m.group(5)) < 60))


def _money_text(value: str) -> str:
    """Valor con punto decimal y dos decimales truncados (numeral 8.1.1.1)."""
    d = _num(value.strip() or "0") or Decimal(0)
    return f"{d.quantize(Decimal('0.01'), rounding=ROUND_DOWN):.2f}"


def _sha384(text: str) -> str:
    return hashlib.sha384(text.encode("utf-8")).hexdigest()


class _Doc:
    """Documento ya ubicado: raíz, tipo, base del contenido (la raíz, Reemplazar o Eliminar) y ajustes."""

    def __init__(self, root, settings: dict):
        self.root, self.doc = root, etree.QName(root).localname
        self.ns = {"n": etree.QName(root).namespace, "ext": EXT, "ds": DS}
        self.settings = settings
        self.rows = _rows(self.doc)
        self.base_name = next((n for n in ("Reemplazar", "Eliminar") if root.find(f"{{{self.ns['n']}}}{n}") is not None), "")
        self.base = f"/{self.doc}" + (f"/{self.base_name}" if self.base_name else "")
        sw_id, pin, _ = hab.creds(settings, "payroll")
        self.sw_id, self.pin = sw_id, pin
        self.verify_cufe = settings.get("verify_cufe", "1") in ("1", "true", "on")
        self.verify_signature = settings.get("verify_signature", "1") in ("1", "true", "on")

    def nodes(self, path: str) -> list:
        return self.root.xpath(_xp(path), namespaces=self.ns)

    def attr(self, path: str) -> str:
        found = self.nodes(path)
        if not found:
            return ""
        return found[0] if isinstance(found[0], str) else found[0].text or ""


#: Porcentaje de HEDDF, HRDDF, HENDF y HRNDF (y los de ajuste). La Ley 2466 de 2025 subió el recargo dominical/festivo (80 % desde 2025-07-01,
#: 90 % desde 2026-07-01) y el anexo v1.0 (2021) no se ha actualizado: no se puede afirmar que la DIAN rechace el valor legal vigente, así que
#: se informa como notificación, no como rechazo. Si la DIAN publica un anexo nuevo o rechaza el valor, volver a «R» (quitar esta lista).
LAW_UPDATED = {f"{prefix}{number}" for prefix in ("NIE", "NIAE") for number in ("092", "097", "102", "107")}


class _Out:
    def __init__(self):
        self.items, self._seen = [], set()

    def add(self, rule_id: str, detail: str = "") -> None:
        key = (rule_id, detail)
        if key not in self._seen:
            self._seen.add(key)
            r = rules()[rule_id]
            if rule_id in LAW_UPDATED:
                detail = f"{detail} (el anexo v1.0 de 2021 no recoge el recargo dominical de la Ley 2466 de 2025)".strip()
            self.items.append(make(rule_id, "N" if rule_id in LAW_UPDATED else r["effect"], r["message"], detail))


# ------------------------------------------------------------------------------------------------ campo a campo
def _list_ok(name: str, value: str) -> bool:
    return value in _fields()["lists"][LIST_OF[name]]


def _bad(d: _Doc, f: dict, value: str, parent) -> str:
    """'' si el valor cumple; 'VLR01' si es un valor negativo; 'x' si incumple formato, tamaño, lista o literal del campo."""
    name, fmt, size = f["name"], f["fmt"], f["size"]
    ns = d.ns["n"]
    if name == "Version":
        return "" if value == VERSION_LITERAL[d.doc] else "x"
    if name == "EncripCUNE":
        return "" if value == "CUNE-SHA384" else "x"
    if name == "TiempoLaborado":                                         # numeral 8.3.1: días con año de 360 y mes de 30; debe ser >= 1
        n = _num(value)
        return "" if n is not None and n >= 1 else "x"
    if name == "CodigoQR":                                               # numeral 13.1: URL del ambiente + CUNE del documento
        info = parent.find(f"{{{ns}}}InformacionGeneral")
        env, cune = (info.get("Ambiente", ""), info.get("CUNE", "")) if info is not None else ("", "")
        return "" if env in QR and value == QR[env] + cune else "x"
    if name in ("CUNE", "CUNENov", "SoftwareSC"):
        return "" if re.fullmatch(r"[0-9a-fA-F]{96}", value) else "x"
    if name == "SoftwareID":
        return "x" if not value or (d.sw_id and value != d.sw_id) else ""
    if name == "Numero":
        expected = parent.get("Prefijo", "") + parent.get("Consecutivo", "")
        return "" if value == expected and not re.search(r"[\s-]", value) else "x"
    if name == "TipoXML":
        return "" if value == XML_TYPE[d.doc] else "x"
    if name == "Idioma":
        return "" if _list_ok(name, value) and (parent.get("Pais") != "CO" or value == "es") else "x"
    if name in LIST_OF:
        return "" if _list_ok(name, value) else "x"
    if name == "Porcentaje" and parent is not None and etree.QName(parent).localname in HOUR_CODE:
        table = _fields()["lists"]["Porcentaje"][HOUR_CODE[etree.QName(parent).localname]][1]
        n = _num(value)
        return "" if n is not None and n == Decimal(table) else "x"
    if fmt == "B":
        return "" if value in ("true", "false") else "x"
    if fmt == "F":
        return "" if _date(value) else "x"
    if fmt == "H":
        return "" if _time(value, size == "14") else "x"
    if fmt == "N":
        if name in DIGITS_ONLY:
            return "" if re.fullmatch(r"\d+", value) and (not size.isdigit() or len(value) <= int(size)) else "x"
        n = _num(value)
        if n is None:
            return "x"
        if re.fullmatch(r"\d+-\d+", size) and not int(size.split("-")[0]) <= len(value) <= int(size.split("-")[1]):
            return "x"
        return "VLR01" if n < 0 else ""
    if size.isdigit() and len(value) > int(size):                        # texto: el tamaño del anexo se toma como máximo
        return "x"
    return ""


def _mandatory(d: _Doc, path: str) -> bool:
    """El grupo debe estar en el documento (ocurrencia mínima 1 en él y en todos sus ancestros)."""
    if path == f"/{d.doc}":
        return True
    row = d.rows.get(path)
    return bool(row) and row["min"] >= 1 and _mandatory(d, row["parent_path"])


def _field_checks(d: _Doc, out: _Out) -> None:
    for f in d.rows.values():
        if not f["id"] or f["name"] == "UBLExtensions":
            continue
        parents = d.nodes(f["parent_path"])
        if not parents:
            if f["min"] >= 1 and _mandatory(d, f["parent_path"]):
                out.add(f["id"], f"{f['path']}: falta")
            continue
        attribute = f["step"].startswith("@")
        for parent in parents:
            if attribute:
                values = [parent.get(f["step"][1:])] if f["step"][1:] in parent.attrib else []
            else:
                values = [e.text or "" for e in parent.findall(f"{{{d.ns['n']}}}{f['step']}")]
            if len(values) < f["min"]:
                out.add(f["id"], f"{f['path']}: falta")
            if f["max"] is not None and len(values) > f["max"]:
                out.add(f["id"], f"{f['path']}: aparece {len(values)} veces (máximo {f['max']})")
            if f["type"] == "G" or (f["fmt"] == "A" and f["size"] == "" and not _special(f)):
                continue
            for value in values:
                verdict = _bad(d, f, value, parent)
                if verdict == "VLR01":
                    out.add("VLR01", f"{f['path']}: {value}")
                elif verdict:
                    out.add(f["id"], f"{f['path']}: {value!r}")


def _special(f: dict) -> bool:
    return f["name"] in ("Version", "EncripCUNE", "TiempoLaborado", "CodigoQR", "CUNE", "SoftwareSC", "SoftwareID", "Numero", "TipoXML",
                         "Idioma") or f["name"] in LIST_OF


# ------------------------------------------------------------------------------------------------ reglas del documento
def _id(d: _Doc, rel: str) -> str:
    return d.rows[f"{d.base}/{rel}"]["id"]


def _namespaces(d: _Doc, out: _Out) -> None:
    """NIE901 / NIAE901: el documento y los espacios de nombres usados llevan su declaración en la cabecera (numeral 2.1)."""
    rid = "NIE901" if d.doc == "NominaIndividual" else "NIAE901"
    declared = set(d.root.nsmap.values())
    used = {etree.QName(e).namespace for e in d.root.iter() if isinstance(e.tag, str)} | \
           {etree.QName(a).namespace for e in d.root.iter() if isinstance(e.tag, str) for a in e.attrib if "}" in a}
    used -= {None, "http://www.w3.org/XML/1998/namespace"}
    if etree.QName(d.root).namespace != NS_OF[d.doc] or not used <= declared:
        out.add(rid, "falta declarar en la raíz: " + ", ".join(sorted((used - declared) or {NS_OF[d.doc]})))


def _signature(d: _Doc, out: _Out) -> None:
    if d.verify_signature:
        ext = d.nodes(f"/{d.doc}/ext:UBLExtensions")
        if len(ext) != 1 or not ext[0].xpath(".//ds:Signature", namespaces=d.ns):
            out.add(d.rows[f"/{d.doc}/ext:UBLExtensions"]["id"], "UBLExtensions debe aparecer una vez y contener ds:Signature")


def _note_type(d: _Doc, out: _Out) -> None:
    """TipoNota 1 = Reemplazar y 2 = Eliminar (tabla 5.5.8)."""
    code = d.attr(f"/{d.doc}/TipoNota")
    expected = {"1": "Reemplazar", "2": "Eliminar"}.get(code)
    if expected and d.base_name != expected:
        out.add(d.rows[f"/{d.doc}/TipoNota"]["id"], f"TipoNota {code} es {expected}, pero el contenido está en '{d.base_name}'")


def _cune_and_security_code(d: _Doc, out: _Out) -> None:
    """CUNE = SHA-384(NumNE + FecNE + HorNE + ValDev + ValDed + ValTolNE + NitNE + DocEmp + TipoXML + PIN + TipAmb), 8.1.1.1 y 8.1.1.4."""
    if not d.pin or not d.verify_cufe or (d.doc == "NominaIndividualDeAjuste" and not d.base_name):
        return
    b = d.base
    deleting = d.base_name == "Eliminar"
    g = d.attr
    values = ["0.00"] * 3 if deleting else [_money_text(g(f"{b}/{n}")) for n in ("DevengadosTotal", "DeduccionesTotal", "ComprobanteTotal")]
    cune = _sha384("".join([g(f"{b}/NumeroSecuenciaXML/@Numero"), g(f"{b}/InformacionGeneral/@FechaGen"), g(f"{b}/InformacionGeneral/@HoraGen"),
                            *values, g(f"{b}/Empleador/@NIT"), "0" if deleting else g(f"{b}/Trabajador/@NumeroDocumento"),
                            g(f"{b}/InformacionGeneral/@TipoXML"), d.pin, g(f"{b}/InformacionGeneral/@Ambiente")]))
    if g(f"{b}/InformacionGeneral/@CUNE").lower() != cune:
        out.add(_id(d, "InformacionGeneral/@CUNE"), "el CUNE no corresponde a los datos del documento y al PIN del software")
    sc = _sha384(g(f"{b}/ProveedorXML/@SoftwareID") + d.pin + g(f"{b}/NumeroSecuenciaXML/@Numero"))
    if g(f"{b}/ProveedorXML/@SoftwareSC").lower() != sc:
        out.add(_id(d, "ProveedorXML/@SoftwareSC"), "SoftwareSC no es SHA-384(SoftwareID + PIN + Numero)")


def _totals(d: _Doc, out: _Out) -> None:
    """NIE187/NIE188: el total es la suma de todos los valores del grupo; NIE189: Comprobante = Devengados - Deducciones (±2.00)."""
    if d.base_name == "Eliminar" or (d.doc == "NominaIndividualDeAjuste" and not d.base_name):
        return
    total = {}
    for group, key in (("Devengados", "DevengadosTotal"), ("Deducciones", "DeduccionesTotal")):
        declared = _num(d.attr(f"{d.base}/{key}").strip())
        if declared is None:
            return                                                       # el formato ya se reportó con su propia regla
        total[key] = declared
        paths = [f["path"] for f in d.rows.values() if f["path"].startswith(f"{d.base}/{group}/") and f["fmt"] == "N" and f["name"] not in NOT_MONEY]
        added = sum((_num((v if isinstance(v, str) else v.text or "").strip()) or Decimal(0) for p in paths for v in d.nodes(p)), Decimal(0))
        rounding = abs(_num(d.attr(f"{d.base}/Redondeo").strip()) or Decimal(0))
        if abs(added - declared) > TOLERANCE and min(abs(added - declared - rounding), abs(added - declared + rounding)) > TOLERANCE:
            out.add(_id(d, key), f"la suma de {group} es {added:.2f} y el total informado {declared:.2f}")
    comp = _num(d.attr(f"{d.base}/ComprobanteTotal").strip())
    if comp is not None and abs(total["DevengadosTotal"] - total["DeduccionesTotal"] - comp) > TOLERANCE:
        out.add(_id(d, "ComprobanteTotal"), f"{total['DevengadosTotal']:.2f} - {total['DeduccionesTotal']:.2f} no es {comp:.2f}")


def check(parsed, root, settings: dict) -> list:
    """Hallazgos oficiales de un NominaIndividual o NominaIndividualDeAjuste. ``parsed`` no hace falta: todo sale de ``root``."""
    name = etree.QName(root).localname
    if name not in NS_OF:
        return []
    d, out = _Doc(root, settings), _Out()
    schema = _schema(name)
    if not schema.validate(root.getroottree()):
        out.items.append(finding("ZB01", " | ".join([f"línea {e.line}: {e.message}" for e in schema.error_log][:5])))
    _namespaces(d, out)
    _signature(d, out)
    _field_checks(d, out)
    if name == "NominaIndividualDeAjuste":
        _note_type(d, out)
    _cune_and_security_code(d, out)
    _totals(d, out)
    return out.items
