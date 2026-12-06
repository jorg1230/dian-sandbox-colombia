"""Reglas oficiales del documento soporte en adquisiciones a no obligados a facturar (DS: Invoice 05) y de su nota de ajuste (NAS: CreditNote 95).

Fuente: Anexo Técnico versión 1.1 (Resolución DIAN 000167 de 2021, hoy compilada en la Resolución Única 000227 de 2025). Los datos de
``support_fields.json`` (numeral 8) y ``support_rules.json`` (numeral 10, más las listas del numeral 16 bajo ``_listas``) salen del PDF con
``tools/extract_support.py``. Cada hallazgo lleva el código y el mensaje oficiales, tal cual vienen en el anexo (con sus erratas), y se informa
como la DIAN: ``Regla: DSAJ25a, Rechazo: El contenido de este atributo no corresponde a ’31’``.

Qué aplica ``check`` (el efecto R/N es el de la tabla de reglas):
  * Por tablas (``PRES``, ``LIT``, ``LIST``, ``NAME``, ``EQ``): presencia de grupos y elementos, literales y listas de códigos del numeral 16.
  * Reglas semánticas escritas a mano: extensiones y firma, numeración dentro del documento (prefijo, rango, vigencia), CUDS, código de
    seguridad del software y QR, procedencia del vendedor (CustomizationID 10/11), partes (NIT, DV, dirección), forma de pago, descuentos,
    tarifas, retenciones informativas, totales, líneas, período y forma de generación de cada línea, nota de ajuste y su referencia.
Lo que no aplica está en ``NOT_IMPLEMENTED``. Las reglas de la firma (DC*) las aplica ``xades.py``; los tamaños y formatos de la tabla 4 no tienen
código de regla en el anexo («rechazo del archivo»), y por eso no se informan aquí.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from functools import lru_cache

from lxml import etree

from . import HERE, make
from .. import habilitacion as hab
from ..ubl import NS, nit_check_digit

EXT = "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent"
DIAN = EXT + "/*[local-name()='DianExtensions']"
SNO = "cac:AccountingSupplierParty/cac:Party"           # vendedor no obligado a facturar
ABS = "cac:AccountingCustomerParty/cac:Party"           # adquirente que genera el documento
TOLERANCE = Decimal("2.00")                             # numeral 6.3.1.1: valores monetarios ±2.00
IVA_TOLERANCE = Decimal("5.00")                         # numeral 6.3.1.2: TaxAmount del IVA ±5.00
QR_URL = {"2": "https://catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey=",
          "1": "https://catalogo-vpfe.dian.gov.co/document/searchqr?documentkey="}
TAX_SCHEME_PARTY = {"01": "IVA", "ZZ": "No aplica"}      # 16.2.5.2
STANDARDS = {"001", "010", "020", "999"}                 # 16.3.5: UNSPSC, GTIN, partida arancelaria y estándar del contribuyente
#: errata del anexo en los XPath de las tablas (el XSD y los ejemplos de la DIAN usan los nombres de la derecha)
XPATH_ERRATA = (("sts:ProviderI/@", "sts:ProviderID/@"), ("sts:softwareID", "sts:SoftwareID"),
                ("/CreditNote/AllowanceCharge", "/CreditNote/cac:AllowanceCharge"), ("cbc:TaxSubtotal", "cac:TaxSubtotal"),
                ("cbc:InvoicePeriod", "cac:InvoicePeriod"))
#: errata del anexo en el ID de una regla (DS: «DASJ08b» en vez de «DSAJ08b»)
ID_ERRATA = {"DSAJ08b": "DASJ08b"}

# ---- reglas por tabla: sufijo de la regla (sin DS/NS), igual para el documento soporte y su nota de ajuste cuando existe en los dos
#: el elemento, atributo o grupo debe estar informado (si su padre existe)
PRES = """AB11a AB12a AB19a AB22a AB24a AB27a AD02a AJ01 AJ02a AJ03 AJ07 AJ13 AJ14 AJ15 AJ19 AJ20 AJ21 AJ39 AK01 AK02 AK03 AK19 AK20 AK21
AK39 AN01 AQ05 AR06 AR07 GB06 GB07 AS04 AS05 AS13 AS15 AT04 AT05 AT09 AT11 AU01 AV01 AV04a AX04 AX05 AX13 AX15 AY04 AY09 AY11 AZ01 AZ02
AZ09 AZ10 BB01 BB02 BB04 BE04 BE08 BF01 BF03 BF04 BG01 BG02 BG03 BG04 BH02 BH03 BH04 FC01 FC02a""".split()
#: literal obligatorio; ``None`` = el literal está entre comillas en el texto de la regla
LIT = {"AB14": None, "AB15": None, "AB16": None, "AB17": None, "AB20": None, "AB21": None, "AB23": "31", "AB25": None, "AB26": None,
       "AB28": None, "AB29": None, "AB31": "800197268", "AB32": None, "AB33": None, "AB34": "4", "AB35": "31", "AD01": None, "AD03": "@remarks",
       "AD08": None, "AJ22": None, "AJ23": None, "AK22": None, "AK23": None, "AK25": "31", "BG05": "CUDS-SHA384", "BH05": "CUDS-SHA384"}
#: el valor debe estar en una lista del numeral 16 (nombre de ``_listas``) o en un conjunto
LIST = {"AD02b": "tipo_operacion", "AD04": "ambiente", "AD07": "ambiente", "AD15a": "moneda", "AJ02b": "tipo_organizacion",
        "AJ26": "responsabilidad", "AK26": "responsabilidad", "AN02": "forma_pago", "AN03a": "medio_pago", "AS16": "tipo_impuesto",
        "AT12": "tipo_impuesto", "AX16": "tipo_impuesto", "AY12": "tipo_impuesto", "AV05": "unidad", "BB05": "unidad",
        "FC03": "forma_generacion", "BF03": "concepto_ajuste", "AJ40": {"01", "ZZ"}, "AK40": {"01", "ZZ"}, "AZ12": STANDARDS,
        "AZ11": STANDARDS}
#: el nombre de un identificador debe corresponder a su código: sufijo -> (elemento del código, tabla código -> nombre)
NAME = {"AS17": ("cbc:ID", "tipo_impuesto"), "AT13": ("cbc:ID", "tipo_impuesto"), "AX17": ("cbc:ID", "tipo_impuesto"),
        "AY13": ("cbc:ID", "tipo_impuesto"), "AJ41": ("cbc:ID", TAX_SCHEME_PARTY), "AK41": ("cbc:ID", TAX_SCHEME_PARTY),
        "FC04": ("cbc:DescriptionCode", "forma_generacion")}
#: igual a una constante o a la divisa del documento
EQ = {"AR02": "doc", "GB02": "doc", "AR04": "COP", "AR03": Decimal(1), "AR05": Decimal(1), "GB03": Decimal(1), "GB05": Decimal(1)}
#: reglas escritas a mano (``_extensions``, ``_header``, ``_parties``, ``_totals``, ``_lines``...); con las tablas forman todo lo que ``check`` informa
HAND = """AA02 AB03 AC03 AB05a AB07a AB08a AB10 AD05a AD05b AD05c AD09a AD09b AB22b AB24b AB27b AB36 AD06 AD10 AD15b AD16 AJ08a AJ08b AJ09
AJ10b AJ12 AJ16a AJ16b AJ17a AJ18 AJ18a AJ18b AJ24a AJ24b AJ25a AJ25b AJ73 AK24a AK24b AN03b AN04 AQ02 AQ03 AQ04 AQ06 AQ07 AR01 AS01a AS02
AS07 AS14 AT02 AT07 AT10 AU02 AU04 AU06 AU08 AU10 AU14 AV02a AV02b AV04b AV06 AX01 AX02 AX07 AX14 AY01 AY02 AY05 AY07 AY10 AZ14 BE02 BE05
BE03 BE06 BG06 BH06 FC02b CDG01 VLR01""".split()

#: reglas que existen en la tabla de la NAS pero no se pueden aplicar a ella (sin InvoiceControl; la tabla de ítem de la NAS está corrida)
DS_ONLY = {"AD09a", "AD09b", "AZ12"}
#: Reglas del anexo que este módulo no aplica: motivo -> sufijos de regla (sin DS/NS; igual para el documento soporte y su nota de ajuste).
#: Todo el resto de ``support_rules.json`` se aplica (ver ``applied``). Las reglas por elemento «Remítase a regla xx15b» las cubre AD15b.
NOT_IMPLEMENTED = {
    "las reglas de la firma (DC01 a DC56) las aplica xades.py": "DC*",
    "comparan con la autorización de numeración (formato 1876) del adquirente en la DIAN: ese dato no viene en el XML":
        "AB05b AB07b AB08b AB11b AB12b AD05e",
    "requieren el registro de proveedores y de software de la DIAN (NIT registrado, software activo)": "AB19b AB24c",
    "estado del RUT del facturador y del proveedor tecnológico: dato de la DIAN": "RUT01",
    "el tipo de documento (InvoiceTypeCode 05, CreditNoteTypeCode 95) es lo que decide que sea DS o NAS: con otro código ya es otro documento": "AD12",
    "la NAS no lleva InvoiceControl (no hay vigencia que comparar) y su tabla de ítem está corrida (NSAZ12/NSAZ13 apuntan a otros atributos)":
        "AD09a AD09b AZ12 AZ13",
    "el rango se informa en el mismo documento y lo cubren AD05b y AD05c (por debajo y por encima)": "AD05d",
    "compara con el valor del documento soporte referenciado: requiere el documento almacenado": "VLR02",
    "comparan el nombre de municipio, departamento o país con la columna de nombres de la lista; los nombres en uso difieren "
    "(p. ej. «Cartagena» frente a «Cartagena De Indias») y el anexo no dice cómo se normalizan": "AJ10a AJ11 AJ17b",
    "«menor a 6 días calendario del SigningTime» admite dos lecturas opuestas (mínimo o máximo de días)": "FC02c",
    "grupos o elementos opcionales (0..1 o 0..N) cuya regla no dice cuándo se omiten, o cuya ocurrencia contradice el efecto":
        "BH01 AT01 AN05 AQ01 BE01 AZ04 AZ05 AZ06 AZ07 AZ08 AZ13 GB04",
    "el límite de la base o la cardinalidad entre documento y líneas no tienen una lectura unívoca": "AQ09 AS01b",
}


@lru_cache(maxsize=1)
def _data():
    rules = json.loads((HERE / "support_rules.json").read_text(encoding="utf-8"))
    meta = {k: rules.pop(k) for k in [k for k in rules if k.startswith("_")]}
    fields = {f["id"]: f for f in json.loads((HERE / "support_fields.json").read_text(encoding="utf-8"))}
    return rules, fields, meta["_listas"], meta["_fuente"]


def rules() -> dict[str, dict]:
    return _data()[0]


def fields() -> dict[str, dict]:
    return _data()[1]


def lists() -> dict:
    return _data()[2]


def applied(doc: str) -> list[str]:
    """IDs de regla que ``check`` puede informar para ``DS`` o ``NAS``."""
    prefix = "DS" if doc == "DS" else "NS"
    names = set(PRES) | set(LIT) | set(LIST) | set(NAME) | set(EQ) | set(HAND)
    out = []
    for s in sorted(names):
        rid = _rid(prefix, s)
        if rid and rules()[rid]["doc"] in (doc, "?") and not (doc == "NAS" and s in DS_ONLY):
            out.append(rid)
    return out


def _rid(prefix: str, suffix: str) -> str | None:
    rid = ID_ERRATA.get(prefix + suffix, prefix + suffix)
    if rid in rules():
        return rid
    return suffix if suffix in ("CDG01", "VLR01") else None


def _dec(text) -> Decimal | None:
    try:
        return Decimal(str(text).strip())
    except InvalidOperation:
        return None


def _trunc(value) -> str:
    """Valor con dos decimales truncados (numeral 14.1.1.2), como entra en el CUDS."""
    return f"{(_dec(value) or Decimal(0)).quantize(Decimal('0.01'), rounding=ROUND_DOWN):.2f}"


def _present(nodes) -> bool:
    return any((isinstance(n, str) and n.strip()) or (not isinstance(n, str) and (len(n) or (n.text or "").strip())) for n in nodes)


def _values(nodes) -> list[str]:
    return [(n if isinstance(n, str) else (n.text or "")).strip() for n in nodes]


class _Doc:
    """El documento que se valida: ruta raíz, hallazgos y accesos por XPath."""

    def __init__(self, parsed, root, settings: dict):
        self.nas = parsed.kind == "support_adjustment"
        self.prefix = "NS" if self.nas else "DS"
        self.doc = "NAS" if self.nas else "DS"
        self.top = "/cn:CreditNote" if self.nas else "/inv:Invoice"
        self.line = "cac:CreditNoteLine" if self.nas else "cac:InvoiceLine"
        self.qty = "cbc:CreditedQuantity" if self.nas else "cbc:InvoicedQuantity"
        self.root, self.parsed, self.settings = root, parsed, settings
        self.out: list = []
        self.seen: set[str] = set()
        self.cust = self.val("cbc:CustomizationID")
        self.currency = self.val("cbc:DocumentCurrencyCode")

    # --- acceso
    def nodes(self, rel: str, ctx=None):
        return (self.root if ctx is None else ctx).xpath(rel, namespaces=NS)

    def val(self, rel: str, ctx=None) -> str:
        v = _values(self.nodes(rel, ctx))
        return v[0] if v else ""

    def dec(self, rel: str, ctx=None) -> Decimal:
        return _dec(self.val(rel, ctx)) or Decimal(0)

    def rid(self, suffix: str) -> str | None:
        rid = _rid(self.prefix, suffix)
        return rid if rid and rules()[rid]["doc"] in (self.doc, "?") else None

    def split(self, rid: str):
        """(padres, paso): los padres del elemento de la regla según su XPath del anexo, y el paso final (hijo o @atributo)."""
        x = rules()[rid]["xpath"]
        for a, b in XPATH_ERRATA:
            x = x.replace(a, b)
        x = x.replace("[X]", ("/CreditNote" if self.nas else "/Invoice") + "/" + EXT)
        x = re.sub(r"sts:(\w+)", r"*[local-name()='\1']", x)
        x = re.sub(r"^/(Invoice|CreditNote)", self.top, x)
        parent, _, step = x.rpartition("/")
        return self.nodes(parent), step

    def required(self, rid: str) -> bool:
        f = fields().get(re.sub(r"[a-z]+$", "", rid))
        return bool(f) and f["occ"][:1] not in ("0", "")

    # --- hallazgos
    def fire(self, suffix: str, detail: str = ""):
        rid = self.rid(suffix)
        if rid and rid not in self.seen:
            self.seen.add(rid)
            r = rules()[rid]
            self.out.append(make(rid, r["effect"], r["message"], detail))

    def when(self, cond, suffix: str, detail: str = ""):
        if cond:
            self.fire(suffix, detail)


# ============================================================================== tablas
def _tables(d: _Doc):
    for s in PRES:
        rid = d.rid(s)
        if rid:
            parents, step = d.split(rid)
            if any(not _present(d.nodes(step, p)) for p in parents):
                d.fire(s, rules()[rid]["xpath"])
    for s, lit in LIT.items():
        rid = d.rid(s)
        if not rid:
            continue
        exact = lit == "@remarks"
        if exact:                                                          # ProfileID: el literal completo (con su espacio final) está en el campo
            lit = (re.findall(r'"([^"]+)"', fields()[rid]["remarks"]) or [None])[0]
        elif lit is None:
            lit = (re.findall(r"[“\"]([^”\"]+)[”\"]", rules()[rid]["rule"]) or [None])[0]
        if lit is None:
            continue
        parents, step = d.split(rid)
        for p in parents:
            vals = [n if isinstance(n, str) else (n.text or "") for n in d.nodes(step, p)] if exact else _values(d.nodes(step, p))
            if (not vals and d.required(rid)) or any(v != lit for v in vals):
                d.fire(s, f"{rules()[rid]['xpath']} debe ser «{lit}»; vino {vals}")
    for s, allowed in LIST.items():
        rid = d.rid(s)
        if not rid or allowed is None or (d.nas and s == "AZ12"):     # en la tabla de la NAS, AZ12 apunta a @schemeName (corrido)
            continue
        codes = lists()[allowed] if isinstance(allowed, str) else allowed
        if s in ("AJ26", "AK26"):
            continue                                                       # lista de códigos separados por «;»: se verifica abajo
        parents, step = d.split(rid)
        for p in parents:
            vals = _values(d.nodes(step, p))
            absent = not vals and s in ("AV05", "BB05")
            if absent or any(v not in codes for v in vals if v):
                d.fire(s, f"{rules()[rid]['xpath']}: {vals} no está en la lista")
    for s, (code_rel, table) in NAME.items():
        rid = d.rid(s)
        if rid:
            names = lists()[table] if isinstance(table, str) else table
            parents, step = d.split(rid)
            for p in parents:
                code, name = d.val(code_rel, p), d.val(step, p)
                if code in names and name != names[code]:
                    d.fire(s, f"{rules()[rid]['xpath']}: «{name}» no es el nombre de {code} («{names[code]}»)")
    for s, want in EQ.items():
        rid = d.rid(s)
        if rid:
            parents, step = d.split(rid)
            for p in parents:
                v = d.val(step, p)
                expected = d.currency if want == "doc" else want
                if v and ((_dec(v) != expected) if isinstance(expected, Decimal) else (v != expected)):
                    d.fire(s, f"{v} debe ser {expected}")


# ============================================================================== extensiones y numeración
def _extensions(d: _Doc):
    dian = d.nodes(DIAN)
    sigs = d.nodes(EXT + "/ds:Signature")
    d.when(not dian or not sigs, "AA02", "faltan sts:DianExtensions o ds:Signature")
    prov = DIAN + "/*[local-name()='SoftwareProvider']/*[local-name()='ProviderID']"
    d.when(d.val(prov) and d.val(prov + "/@schemeID") and d.val(prov + "/@schemeID") != nit_check_digit(d.val(prov)), "AB22b",
           f"DV {d.val(prov + '/@schemeID')}, calculado {nit_check_digit(d.val(prov))}")
    d.when(len(dian) > 1, "AB03")
    d.when(len(sigs) > 1, "AC03")
    if d.nas:
        return
    auth = d.val(DIAN + "/*[local-name()='InvoiceControl']/*[local-name()='InvoiceAuthorization']")
    d.when(not auth.isdigit(), "AB05a", f"InvoiceAuthorization «{auth}»")
    issue = _iso(d.val("cbc:IssueDate"))
    start = _iso(d.val(DIAN + "//*[local-name()='AuthorizationPeriod']/cbc:StartDate"))
    end = _iso(d.val(DIAN + "//*[local-name()='AuthorizationPeriod']/cbc:EndDate"))
    if issue and start:
        d.when(start > issue, "AB07a", f"StartDate {start} > IssueDate {issue}")
        d.when(issue < start, "AD09a")
    if issue and end:
        d.when(end < issue, "AB08a", f"EndDate {end} < IssueDate {issue}")
        d.when(issue > end, "AD09b")
    number = d.val("cbc:ID")
    prefix = d.val(DIAN + "//*[local-name()='AuthorizedInvoices']/*[local-name()='Prefix']")
    d.when(not re.fullmatch(r"[A-Za-z0-9]+", number), "AD05a", f"ID «{number}»")
    d.when(not number.startswith(prefix), "AB10", f"ID «{number}» no empieza por el prefijo «{prefix}»")
    digits = number[len(prefix):] if number.startswith(prefix) else number
    low = _dec(d.val(DIAN + "//*[local-name()='AuthorizedInvoices']/*[local-name()='From']"))
    high = _dec(d.val(DIAN + "//*[local-name()='AuthorizedInvoices']/*[local-name()='To']"))
    if digits.isdigit():
        d.when(low is not None and int(digits) < low, "AD05b", f"número {digits} < From {low}")
        d.when(high is not None and int(digits) > high, "AD05c", f"número {digits} > To {high}")


def _iso(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def _header(d: _Doc):
    d.when(not re.fullmatch(r"\d{2}:\d{2}:\d{2}-05:00", d.val("cbc:IssueTime")), "AD10", f"IssueTime «{d.val('cbc:IssueTime')}»")
    declared = d.val("cbc:LineCountNumeric")
    d.when(declared != str(len(d.nodes(d.line))), "AD16", f"LineCountNumeric {declared}, líneas {len(d.nodes(d.line))}")
    # la divisa de todos los importes debe ser la del documento (excepto extensiones); las reglas por elemento remiten a esta
    bad = [n for n in d.nodes("//*[@currencyID]") if not n.xpath("ancestor::ext:UBLExtensions", namespaces=NS)
           and n.get("currencyID") != d.currency]
    d.when(bad, "AD15b", f"currencyID distinto de {d.currency} en {[etree.QName(n).localname for n in bad][:4]}")
    d.when(d.currency != "COP" and not d.nodes("cac:PaymentExchangeRate"), "AR01", f"divisa {d.currency} sin tasa de cambio")
    # valores monetarios y porcentajes positivos (VLR01)
    neg = [n for n in d.nodes("//*[substring(local-name(), string-length(local-name()) - 5) = 'Amount' or local-name() = 'Percent']")
           if not n.xpath("ancestor::ext:UBLExtensions", namespaces=NS) and (_dec(n.text) or 0) < 0]
    d.when(neg, "VLR01", f"valor negativo en {[etree.QName(n).localname for n in neg][:4]}")


def _crypto(d: _Doc):
    env, number, uuid = d.val("cbc:ProfileExecutionID"), d.val("cbc:ID"), d.val("cbc:UUID")
    url = QR_URL.get(env, "") + uuid
    qr = d.val(DIAN + "/*[local-name()='QRCode']")
    d.when(url not in qr, "AB36", f"el QR no contiene {url}")
    software_id, pin, _ = hab.creds(d.settings, "support")
    if not pin:
        return                                                                 # sin el PIN del software no se pueden verificar los hashes
    sid = d.val(DIAN + "/*[local-name()='SoftwareProvider']/*[local-name()='SoftwareID']")
    d.when(software_id and sid != software_id, "AB24b", f"software {sid}, configurado {software_id}")
    code = d.val(DIAN + "/*[local-name()='SoftwareSecurityCode']")
    d.when(code != hashlib.sha384((sid + pin + number).encode()).hexdigest(), "AB27b")
    iva = sum((d.dec("cbc:TaxAmount", t) for t in d.nodes("cac:TaxTotal[cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme/cbc:ID='01']")), Decimal(0))
    seller = d.val(SNO + "/cac:PartyTaxScheme/cbc:CompanyID")
    buyer = d.val(ABS + "/cac:PartyTaxScheme/cbc:CompanyID")
    pre = "".join((number, d.val("cbc:IssueDate"), d.val("cbc:IssueTime"), _trunc(d.val("cac:LegalMonetaryTotal/cbc:LineExtensionAmount")),
                   "01", _trunc(iva), _trunc(d.val("cac:LegalMonetaryTotal/cbc:PayableAmount")), seller, buyer, pin, env))
    d.when(uuid != hashlib.sha384(pre.encode()).hexdigest(), "AD06", "CUDS recalculado distinto del informado")


def _signing_date(d: _Doc) -> date | None:
    text = d.val("//*[local-name()='SigningTime']")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=-5))).date()
    except ValueError:
        return None


# ============================================================================== partes y pago
def _party_ids(d: _Doc, party: str, seller: bool):
    comp = party + "/cac:PartyTaxScheme/cbc:CompanyID"
    nit, scheme, dv = d.val(comp), d.val(comp + "/@schemeName"), d.val(comp + "/@schemeID")
    needs_dv = scheme == "31" and (not seller or d.cust == "10")
    pfx = "AJ" if seller else "AK"
    d.when(needs_dv and not dv, pfx + "24a", f"CompanyID {nit} schemeName=31 sin DV")
    d.when(needs_dv and dv and dv != nit_check_digit(nit), pfx + "24b", f"DV {dv}, calculado {nit_check_digit(nit)}")
    codes = d.val(party + "/cac:PartyTaxScheme/cbc:TaxLevelCode")
    bad = [c for c in codes.split(";") if c.strip() and c.strip() not in lists()["responsabilidad"]]
    d.when(bad, pfx + "26", f"TaxLevelCode {bad}")


def _parties(d: _Doc):
    _party_ids(d, SNO, True)
    _party_ids(d, ABS, False)
    scheme = d.val(SNO + "/cac:PartyTaxScheme/cbc:CompanyID/@schemeName")
    d.when(d.cust == "10" and scheme != "31", "AJ25a", f"schemeName «{scheme}» con CustomizationID 10")
    d.when(d.cust == "11" and scheme not in lists()["tipo_id"], "AJ25b", f"schemeName «{scheme}»")
    a = SNO + "/cac:PhysicalLocation/cac:Address"
    present = lambda rel: _present(d.nodes(a + "/" + rel))                       # noqa: E731
    if d.cust == "10":
        need = ("cbc:ID", "cbc:CityName", "cbc:PostalZone", "cbc:CountrySubentity", "cbc:CountrySubentityCode", "cac:AddressLine/cbc:Line",
                "cac:Country/cbc:IdentificationCode")
        miss = [r for r in need if not present(r)]
        d.when(miss, "AJ08a", f"falta {miss}")
        d.when(d.val(a + "/cbc:ID") and d.val(a + "/cbc:ID") not in lists()["municipio"], "AJ09")
        d.when(d.val(a + "/cbc:CountrySubentityCode") and d.val(a + "/cbc:CountrySubentityCode") not in lists()["departamento"], "AJ12")
        d.when(d.val(a + "/cbc:PostalZone") and d.val(a + "/cbc:PostalZone") not in lists()["codigo_postal"], "AJ73")
        d.when(d.val(a + "/cac:Country/cbc:IdentificationCode") != "CO", "AJ16a")
        d.when(d.val(a + "/cac:Country/cbc:Name") != "Colombia", "AJ17a")
        lang = d.val(a + "/cac:Country/cbc:Name/@languageID")
        d.when(lang != "es", "AJ18a")                                      # en la NAS la regla se llama AJ18 (sin letra)
        d.when(lang != "es", "AJ18")
    elif d.cust == "11":
        miss = [r for r in ("cbc:CityName", "cac:Country/cbc:IdentificationCode") if not present(r)]
        d.when(miss, "AJ08b", f"falta {miss}")
        d.when(not present("cbc:CityName"), "AJ10b")
        d.when(d.val(a + "/cac:Country/cbc:IdentificationCode").upper() not in lists()["pais"], "AJ16b")
        d.when(d.val(a + "/cac:Country/cbc:Name/@languageID").lower() not in lists()["idioma"], "AJ18b")
    for addr in d.nodes("//cac:Address"):
        code, dept = d.val("cbc:ID", addr), d.val("cbc:CountrySubentityCode", addr)
        d.when(code and dept and code[:2] != dept, "CDG01", f"municipio {code}, departamento {dept}")


def _payment(d: _Doc):
    form, code, due = d.val("cac:PaymentMeans/cbc:ID"), d.val("cac:PaymentMeans/cbc:PaymentMeansCode"), d.val("cac:PaymentMeans/cbc:PaymentDueDate")
    d.when(form == "1" and not code, "AN03b")
    d.when(form == "2" and not due, "AN04")


# ============================================================================== importes
def _allowances(d: _Doc, ctx, doc_level: bool):
    prefix = "AQ" if doc_level else "BE"
    items = d.nodes("cac:AllowanceCharge", ctx)
    ids = [d.val("cbc:ID", i) for i in items]
    d.when(ids != [str(n) for n in range(1, len(items) + 1)], prefix + "02", f"ID {ids}")
    for i in items:
        flag, amount, base, factor = d.val("cbc:ChargeIndicator", i), d.dec("cbc:Amount", i), d.dec("cbc:BaseAmount", i), d.dec("cbc:MultiplierFactorNumeric", i)
        d.when(flag not in ("true", "false"), prefix + "03", f"ChargeIndicator «{flag}»")
        d.when(factor > 100, prefix + ("06" if doc_level else "05"))
        d.when(abs(amount - base * factor / 100) > TOLERANCE or (flag == "false" and amount > base), prefix + ("07" if doc_level else "06"),
               f"Amount {amount}, base {base}, factor {factor}")
        d.when(doc_level and flag == "false" and not d.val("cbc:AllowanceChargeReasonCode", i), "AQ04")


def _tax_groups(d: _Doc, ctx, tag: str, rules_pfx: str):
    """TaxTotal o WithholdingTaxTotal de un nivel (documento o línea): un grupo por tributo, suma de subtotales y producto base x tarifa."""
    totals = d.nodes(tag, ctx)
    schemes = [d.val("cac:TaxSubtotal[1]/cac:TaxCategory/cac:TaxScheme/cbc:ID", t) for t in totals]
    if rules_pfx != "AT":                                                  # AT01 («no se encuentra el grupo») no tiene condición
        d.when(len(schemes) != len(set(schemes)), rules_pfx + ("01a" if rules_pfx == "AS" else "01"), f"tributos repetidos {schemes}")
    for t in totals:
        subs = d.nodes("cac:TaxSubtotal", t)
        scheme = d.val("cac:TaxSubtotal[1]/cac:TaxCategory/cac:TaxScheme/cbc:ID", t)
        tol = IVA_TOLERANCE if scheme == "01" else TOLERANCE
        total = sum((d.dec("cbc:TaxAmount", s) for s in subs), Decimal(0))
        d.when(abs(d.dec("cbc:TaxAmount", t) - total) > tol, rules_pfx + "02", f"TaxAmount {d.val('cbc:TaxAmount', t)}, suma {total}")
        for s in subs:
            pct = _dec(d.val("cac:TaxCategory/cbc:Percent", s))
            if pct is not None:
                d.when(abs(d.dec("cbc:TaxAmount", s) - d.dec("cbc:TaxableAmount", s) * pct / 100) > tol, rules_pfx + "07",
                       f"{d.val('cbc:TaxAmount', s)} <> {d.val('cbc:TaxableAmount', s)} x {pct}%")
            sid = d.val("cac:TaxCategory/cac:TaxScheme/cbc:ID", s)
            table = {"01": "tarifa_iva", "05": "tarifa_reteiva", "06": "tarifa_reterenta"}.get(sid)
            rate_rule = {"AS": "AS14", "AT": "AT10", "AX": "AX14", "AY": "AY10"}[rules_pfx]
            if rate_rule == "AT10" and pct is None:
                d.fire(rate_rule, "Percent no informado")
            elif table and pct is not None and pct not in {Decimal(x) for x in lists()[table]}:
                d.fire(rate_rule, f"tarifa {pct} no está en la tabla 16.3.8 de {sid}")


def _totals(d: _Doc):
    lm = "cac:LegalMonetaryTotal"
    lines = d.nodes(d.line)
    ext = d.dec(lm + "/cbc:LineExtensionAmount")
    d.when(abs(ext - sum((d.dec("cbc:LineExtensionAmount", ln) for ln in lines), Decimal(0))) > TOLERANCE, "AU02")
    bases = sum((d.dec("cbc:TaxableAmount", s) for s in d.nodes(d.line + "/cac:TaxTotal/cac:TaxSubtotal")), Decimal(0))
    d.when(abs(d.dec(lm + "/cbc:TaxExclusiveAmount") - bases) > TOLERANCE, "AU04", f"{d.val(lm + '/cbc:TaxExclusiveAmount')} <> {bases}")
    taxes = sum((d.dec("cbc:TaxAmount", t) for t in d.nodes("cac:TaxTotal")), Decimal(0))
    incl = d.dec(lm + "/cbc:TaxInclusiveAmount")
    d.when(abs(ext + taxes - incl) > TOLERANCE, "AU06", f"{ext} + {taxes} <> {incl}")
    disc = sum((d.dec("cbc:Amount", a) for a in d.nodes("cac:AllowanceCharge[cbc:ChargeIndicator='false']")), Decimal(0))
    chrg = sum((d.dec("cbc:Amount", a) for a in d.nodes("cac:AllowanceCharge[cbc:ChargeIndicator='true']")), Decimal(0))
    d.when(abs(d.dec(lm + "/cbc:AllowanceTotalAmount") - disc) > TOLERANCE, "AU08")
    d.when(abs(d.dec(lm + "/cbc:ChargeTotalAmount") - chrg) > TOLERANCE, "AU10")
    d.when(abs(d.dec(lm + "/cbc:PayableAmount") - (incl - d.dec(lm + "/cbc:AllowanceTotalAmount") + d.dec(lm + "/cbc:ChargeTotalAmount"))) > TOLERANCE, "AU14")
    _allowances(d, None, True)
    _tax_groups(d, None, "cac:TaxTotal", "AS")
    if not d.nas:
        _tax_groups(d, None, "cac:WithholdingTaxTotal", "AT")


def _lines(d: _Doc):
    lines = d.nodes(d.line)
    ids = [d.val("cbc:ID", ln) for ln in lines]
    d.when(len(ids) != len(set(ids)), "AV02a", f"IDs {ids}")
    d.when(ids != [str(n) for n in range(1, len(lines) + 1)], "AV02b", f"IDs {ids}")
    for ln in lines:
        d.when(d.dec(d.qty, ln) < 0, "AV04b")
        qty, price, base = d.dec(d.qty, ln), d.dec("cac:Price/cbc:PriceAmount", ln), d.dec("cac:Price/cbc:BaseQuantity", ln) or Decimal(1)
        net = sum((d.dec("cbc:Amount", a) * (1 if d.val("cbc:ChargeIndicator", a) == "true" else -1) for a in d.nodes("cac:AllowanceCharge", ln)), Decimal(0))
        d.when(abs(d.dec("cbc:LineExtensionAmount", ln) - (qty * price / base + net)) > TOLERANCE, "AV06",
               f"línea {d.val('cbc:ID', ln)}: {d.val('cbc:LineExtensionAmount', ln)} <> {qty} x {price} / {base} + {net}")
        _allowances(d, ln, False)
        _tax_groups(d, ln, "cac:TaxTotal", "AX")
        for std in d.nodes("cac:Item/cac:StandardItemIdentification/cbc:ID", ln):         # DSAZ14: schemeAgencyID de la tabla 16.3.5
            want = {"001": "10", "010": "9", "020": "195"}.get(std.get("schemeID", ""))
            d.when(want and std.get("schemeAgencyID") != want, "AZ14", f"schemeID {std.get('schemeID')}, agencia {std.get('schemeAgencyID')}")
        if not d.nas:
            _tax_groups(d, ln, "cac:WithholdingTaxTotal", "AY")
            for s in d.nodes("cac:WithholdingTaxTotal/cac:TaxSubtotal", ln):
                scheme = d.val("cac:TaxCategory/cac:TaxScheme/cbc:ID", s)
                iva = d.nodes("cac:TaxTotal[cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme/cbc:ID='01']/cbc:TaxAmount", ln)
                expect = _dec(iva[0].text) if scheme == "05" and iva else d.dec("cbc:LineExtensionAmount", ln)   # ReteIVA: la base es el IVA
                d.when(abs(d.dec("cbc:TaxableAmount", s) - expect) > TOLERANCE, "AY05", f"base {d.val('cbc:TaxableAmount', s)} <> {expect}")
            # forma de generación y fecha de la compra de la línea (DSFC)
            period = d.val("cac:InvoicePeriod/cbc:StartDate", ln)
            signed = _signing_date(d)
            d.when(d.val("cac:InvoicePeriod/cbc:DescriptionCode", ln) == "1" and signed and period != signed.isoformat(), "FC02b",
                   f"StartDate {period}, SigningTime {signed}")


def _reference(d: _Doc):
    if d.nas:
        ref = "cac:BillingReference/cac:InvoiceDocumentReference"
        when = _iso(d.val(ref + "/cbc:IssueDate"))
        issue = _iso(d.val("cbc:IssueDate"))
        d.when(when and issue and when > issue, "BG06", f"fecha del DS {when} posterior a la de la nota {issue}")
    else:
        ref = "cac:BillingReference/cac:CreditNoteDocumentReference"
        when = _iso(d.val(ref + "/cbc:IssueDate"))
        issue = _iso(d.val("cbc:IssueDate"))
        d.when(when and issue and when > issue, "BH06", f"fecha de la nota {when} posterior a la del DS {issue}")


def check(parsed, root, settings: dict | None = None) -> list:
    """Hallazgos del Anexo Técnico del documento soporte para un DS o una NAS ya leídos (``ubl.parse``); ``[]`` para otros documentos.

    ``settings``: los ajustes del simulador. Solo se usan el ID y el PIN del software de documento soporte (``habilitacion.creds``): sin PIN
    no se verifican el CUDS (AD06), la huella del software (AB27b) ni el software autorizado (AB24b).
    """
    if root is None or parsed is None or parsed.kind not in hab.SUPPORT_KINDS:
        return []
    d = _Doc(parsed, root, settings or {})
    _tables(d)
    _extensions(d)
    _header(d)
    _parties(d)
    _payment(d)
    _totals(d)
    _lines(d)
    _reference(d)
    _crypto(d)
    return d.out
