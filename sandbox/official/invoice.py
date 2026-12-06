"""Reglas de contenido de la factura electrónica de venta, la nota crédito y la nota débito (anexo técnico 1.9, numerales 6 y 8).

``check(parsed, root, settings)`` devuelve ``Finding`` con el código y el mensaje oficiales (``official.finding``): ``F*`` para Invoice,
``C*`` para CreditNote y ``D*`` para DebitNote. Cada regla se registra por su identificador «base» (``AD01`` = ``FAD01``/``CAD01``/``DAD01``)
y se expande al prefijo del documento solo si esa regla existe en ``rules.json``; el efecto (rechazo/notificación) sale de ahí, así que
una regla que cambia de efecto entre factura y nota se comporta como el anexo.

No lee el PDF: las listas de códigos (numeral 13) ya no vienen en el anexo 1.9 sino en la caja de herramientas de la DIAN, por eso las
reglas «el valor debe estar en la lista» no se implementan (``tools/coverage.py`` las clasifica). Las reglas que dependen de datos de la
DIAN (RUT, rangos de numeración vigentes, existencia del documento referenciado) tampoco.

``settings`` opcional que entiende este módulo: ``technical_key`` (clave técnica del rango, para el CUFE), ``software_pin`` (PIN del
software: CUDE de las notas, CUFE de la factura de contingencia 03 y huella del software), ``environment`` (``1``/``2`` del servicio al que
se envió). Si falta el dato, la regla que lo necesita no se evalúa.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from lxml import etree

from . import finding, rules
from ..ubl import NS, cufe_preimage, nit_check_digit, software_security_code

NSP = {**NS, "xades": "http://uri.etsi.org/01903/v1.3.2#"}
EXT = "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/sts:DianExtensions"
TOL = Decimal("2.00")          # 5.2.1.1: valores monetarios, más o menos 2.00
TOL_IVA = Decimal("5.00")      # 5.2.1.2: cbc:TaxAmount del IVA, más o menos 5.00
CENTS = Decimal("0.01")
CO = timezone(timedelta(hours=-5))
AGENCY = "CO, DIAN (Dirección de Impuestos y Aduanas Nacionales)"

#: prefijo de la regla -> (elemento raíz, nsprefix, línea, cantidad, totales, tipo)
DOCS = {
    "Invoice": ("F", "inv", "InvoiceLine", "InvoicedQuantity", "LegalMonetaryTotal", "InvoiceTypeCode"),
    "CreditNote": ("C", "cn", "CreditNoteLine", "CreditedQuantity", "LegalMonetaryTotal", "CreditNoteTypeCode"),
    "DebitNote": ("D", "dn", "DebitNoteLine", "DebitedQuantity", "RequestedMonetaryTotal", "DebitNoteTypeCode"),
}
PREFIXES = "FCD"

#: base -> nota. Se llena sola con ``spec`` y ``impl``; ``PARTIAL`` marca las que cubren solo una parte del texto oficial.
IMPLEMENTED: dict[str, str] = {}
PARTIAL: dict[str, str] = {
    "AD15a": "solo el formato de 3 letras mayúsculas; la lista ISO 4217 está en la caja de herramientas",
    "AD12a": "solo para factura (01, 02, 03, 04, numerales 6.1.3 y 12); la lista de la nota está en la caja de herramientas",
    "AD09e": "compara con SigningTime convertido a UTC-5; el anexo no dice en qué zona se compara",
    "AU04": "solo si cada línea tiene a lo más un TaxSubtotal y no hay descuentos o cargos globales; el anexo no da la fórmula",
    "BG04@CD": "solo que el CUFE/CUDE referenciado esté informado; que exista en la DIAN no se puede saber",
    "AS01a": "duplicados del mismo tributo y tributos de línea sin total en la cabecera",
    "AT01": "solo que no se repita el mismo tributo; el resto del texto depende de las retenciones a nivel de línea",
    "AX01": "solo que no se repita el mismo tributo en una línea",
    "AB27b": "solo si el simulador conoce el PIN del software (settings.software_pin)",
    "AD06": "solo si el simulador conoce la clave técnica (factura) o el PIN (notas, contingencia 03)",
    "BF03a@CD": "solo CustomizationID 22 con ResponseCode 2",
    "AU14": "no se evalúa con anticipos: el anexo define $PrepaidAmount pero no lo resta en la fórmula",
}
#: base o identificador completo -> motivo explícito de por qué no se implementa (el resto lo deduce tools/coverage.py del texto de la regla).
NOT_IMPLEMENTED: dict[str, str] = {
    "AD02": "tabla fuera del anexo (13.1.5.x tipos de operación)",
    "AD12b": "tabla fuera del anexo (13.1.3 tipos de documento)",
    "AD05e": "depende de datos de la DIAN (autorizaciones de numeración del emisor)",
    "AK19": "ambigua: el texto dice «Notificación» y la tabla «Rechazo», y depende de condiciones del adquirente",
    "AK51": "ambigua: la tabla la marca como rechazo y el campo es 0..1 (el adquirente sin correo ni teléfono no tiene contacto)",
    "AJ49": "ambigua: la tabla la marca como rechazo, el campo es 0..1 y el mensaje habla de otro grupo (PartyLegalEntity)",
    "AQ02": "ambigua: el texto citado es el de la numeración de líneas, no el de los cargos globales",
    "AQ09": "ambigua: el texto mezcla rechazo y notificación y dos bases distintas",
    "AV08a": "tabla fuera del anexo (tipo de operación 11 y 13.3.13 mandatos)",
    "CTG01": "depende de los períodos de contingencia que declara la DIAN",
}
CHECKS: list = []
SPECS: list[tuple] = []


# ----------------------------------------------------------------------------------------------------------- identificadores
def ids_for(base: str, pre: str) -> list[str]:
    """Identificador oficial de ``base`` para el prefijo ``pre`` (``BF01@CD``: solo notas). Las reglas ``a``/``b`` de la factura a veces
    son una sola en la nota; ``CDG01``, ``VLR01``… no llevan prefijo de documento."""
    base, _, only = base.partition("@")
    if only and pre not in only:
        return []
    known = rules()
    for rid in (base, pre + base, pre + base[:-1] if base[-1] in "ab" else ""):
        if rid in known:
            return [rid]
    return []


def all_ids(base: str) -> list[str]:
    return list(dict.fromkeys(i for pre in PREFIXES for i in ids_for(base, pre)))


def impl(*bases: str):
    def deco(fn):
        for b in bases:
            IMPLEMENTED.setdefault(b, "")
        CHECKS.append(fn)
        return fn
    return deco


def spec(kind: str, base: str, each: str | None, rel: str, arg=None, cond=None) -> None:
    """Regla declarativa. ``each``: contextos (None = la raíz); ``rel``: ruta desde cada contexto; ``cond(nodo)``: cuándo aplica."""
    IMPLEMENTED.setdefault(base, "")
    SPECS.append((kind, base, each, rel, arg, cond))


# ----------------------------------------------------------------------------------------------------------------- contexto
def _text(node) -> str:
    if isinstance(node, str):
        return node.strip()
    return (node.text or "").strip() if node is not None else ""


def _has(node) -> bool:
    return bool(_text(node)) or (not isinstance(node, str) and len(node) > 0)


def _d(text) -> Decimal | None:
    try:
        return Decimal(str(text).strip())
    except (InvalidOperation, ValueError):
        return None


def _near(a: Decimal, b: Decimal, tol: Decimal = TOL) -> bool:
    return abs(a.quantize(CENTS, ROUND_HALF_EVEN) - b.quantize(CENTS, ROUND_HALF_EVEN)) <= tol


class Ctx:
    def __init__(self, root, parsed, settings):
        name = etree.QName(root).localname
        self.root, self.p, self.s, self.name = root, parsed, settings or {}, name
        self.pre, ns, line, qty, tot, tcode = DOCS[name]
        self.v = {"L": f"cac:{line}", "Q": f"cbc:{qty}", "T": f"cac:{tot}", "TC": f"cbc:{tcode}", "X": EXT,
                  "S": "cac:AccountingSupplierParty/cac:Party", "C": "cac:AccountingCustomerParty/cac:Party"}
        self.out: dict[str, object] = {}

    def xp(self, path: str, node=None) -> list:
        return (self.root if node is None else node).xpath(path.format(**self.v), namespaces=NSP)

    def t(self, path: str, node=None) -> str:
        r = self.xp(path, node)
        return _text(r[0]) if r else ""

    def num(self, path: str, node=None) -> Decimal | None:
        r = self.xp(path, node)
        return _d(_text(r[0])) if r else None

    def total(self, name: str) -> Decimal | None:
        return self.num("{T}/cbc:" + name)

    def emit(self, base: str, detail: str = "") -> None:
        for rid in ids_for(base, self.pre):
            self.out.setdefault(rid, finding(rid, detail))

    @property
    def custom(self) -> str:
        return self.t("cbc:CustomizationID")

    @property
    def issued(self) -> date | None:
        try:
            return date.fromisoformat(self.t("cbc:IssueDate"))
        except ValueError:
            return None


def check(parsed, root, settings=None) -> list:
    """Reglas de contenido de factura (F), nota crédito (C) y nota débito (D). Otros documentos devuelven ``[]``."""
    name = etree.QName(root).localname if root is not None else ""
    if name not in DOCS or etree.QName(root).namespace != NS[DOCS[name][1]]:
        return []
    if parsed is not None and parsed.kind not in ("invoice", "credit_note", "debit_note"):
        return []                                  # documento soporte y su ajuste usan Invoice/CreditNote pero otro anexo
    c = Ctx(root, parsed, settings)
    for kind, base, each, rel, arg, cond in SPECS:
        _run_spec(c, kind, base, each, rel, arg, cond)
    for fn in CHECKS:
        fn(c)
    return list(c.out.values())


def _run_spec(c: Ctx, kind, base, each, rel, arg, cond) -> None:
    if isinstance(arg, dict):                              # literal distinto por documento
        arg = arg.get(c.pre)
        if arg is None:
            return
    for n in ([c.root] if each is None else c.xp(each)):
        if cond and not cond(n):
            continue
        if kind == "all":                                  # todos los elementos de la lista deben venir con contenido
            missing = [r for r in rel if not any(_has(x) for x in c.xp(r, n))]
            ok, why = not missing, "falta " + ", ".join(missing)
        else:
            nodes = c.xp(rel, n) if rel != "." else [n]
            first = _text(nodes[0]) if nodes else None
            if kind == "grp":
                ok = bool(nodes)
            elif kind == "req":
                ok = any(_has(x) for x in nodes)
            elif kind == "lit":
                ok = first == arg
            elif kind == "in":
                ok = first in arg
            else:                                                                    # "re"
                ok = first is not None and re.fullmatch(arg, first) is not None
            why = f"{rel}: {first!r}" if nodes else f"{rel}: no informado"
        if not ok:
            c.emit(base, why)
            return


# ============================================================================================================== cabecera y control
SIG = "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature"
_dian_scheme = lambda n: n.get("schemeName") == "31"            # noqa: E731  (identificado por NIT)

spec("lit", "AD01", None, "cbc:UBLVersionID", "UBL 2.1")
spec("lit", "AD03", None, "cbc:ProfileID", {"F": "DIAN 2.1: Factura Electrónica de Venta",
                                            "C": "DIAN 2.1: Nota Crédito de Factura Electrónica de Venta",
                                            "D": "DIAN 2.1: Nota Débito de Factura Electrónica de Venta"})
spec("in", "AD04", None, "cbc:ProfileExecutionID", ("1", "2"))
spec("re", "AD05a", None, "cbc:ID", r"[A-Za-z0-9]+")
spec("in", "AD07", None, "cbc:UUID/@schemeID", ("1", "2"))
spec("lit", "AD08", None, "cbc:UUID/@schemeName", {"F": "CUFE-SHA384", "C": "CUDE-SHA384", "D": "CUDE-SHA384"})
spec("re", "AD10", None, "cbc:IssueTime", r"\d{2}:\d{2}:\d{2}-05:00")
spec("in", "AD12a", None, "{TC}", ("01", "02", "03", "04"), cond=lambda n: etree.QName(n).localname == "Invoice")
spec("re", "AD15a", None, "cbc:DocumentCurrencyCode", r"[A-Z]{3}")
spec("all", "AA02", None, ["ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/sts:DianExtensions",
                           "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature"])
spec("req", "AB05a", None, "{X}/sts:InvoiceControl/sts:InvoiceAuthorization")
spec("req", "AB11a", None, "{X}/sts:InvoiceControl/sts:AuthorizedInvoices/sts:From")
spec("req", "AB12a", None, "{X}/sts:InvoiceControl/sts:AuthorizedInvoices/sts:To")
spec("lit", "AB14", None, "{X}/sts:InvoiceSource/cbc:IdentificationCode", "CO")
spec("lit", "AB15", None, "{X}/sts:InvoiceSource/cbc:IdentificationCode/@listAgencyID", "6")
spec("lit", "AB16", None, "{X}/sts:InvoiceSource/cbc:IdentificationCode/@listAgencyName", "United Nations Economic Commission for Europe")
spec("lit", "AB17", None, "{X}/sts:InvoiceSource/cbc:IdentificationCode/@listSchemeURI",
     "urn:oasis:names:specification:ubl:codelist:gc:CountryIdentificationCode-2.1")
spec("req", "AB19a", None, "{X}/sts:SoftwareProvider/sts:ProviderID")
spec("req", "AB24a", None, "{X}/sts:SoftwareProvider/sts:SoftwareID")
spec("lit", "AB25", None, "{X}/sts:SoftwareProvider/sts:SoftwareID/@schemeAgencyID", "195")
spec("lit", "AB26", None, "{X}/sts:SoftwareProvider/sts:SoftwareID/@schemeAgencyName", AGENCY)
spec("req", "AB27a", None, "{X}/sts:SoftwareSecurityCode")
spec("lit", "AB28", None, "{X}/sts:SoftwareSecurityCode/@schemeAgencyID", "195")
spec("lit", "AB29", None, "{X}/sts:SoftwareSecurityCode/@schemeAgencyName", AGENCY)
spec("lit", "AB31", None, "{X}/sts:AuthorizationProvider/sts:AuthorizationProviderID", "800197268")
spec("lit", "AB32", None, "{X}/sts:AuthorizationProvider/sts:AuthorizationProviderID/@schemeAgencyID", "195")
spec("lit", "AB33", None, "{X}/sts:AuthorizationProvider/sts:AuthorizationProviderID/@schemeAgencyName", AGENCY)
spec("req", "AB34", "{X}/sts:AuthorizationProvider/sts:AuthorizationProviderID", "@schemeID", cond=_dian_scheme)
spec("lit", "AB35", None, "{X}/sts:AuthorizationProvider/sts:AuthorizationProviderID/@schemeName", "31")
spec("req", "AB36", None, "{X}/sts:QRCode")
spec("req", "AB22a", "{X}/sts:SoftwareProvider/sts:ProviderID", "@schemeID", cond=_dian_scheme)


@impl("AB03", "AC03")
def _single_extension(c: Ctx) -> None:
    if len(c.xp("ext:UBLExtensions/ext:UBLExtension[ext:ExtensionContent/sts:DianExtensions]")) > 1:
        c.emit("AB03")
    if len(c.xp("ext:UBLExtensions/ext:UBLExtension[ext:ExtensionContent/ds:Signature]")) > 1:
        c.emit("AC03")


@impl("AB22b", "AJ24b", "AK25")
def _check_digits(c: Ctx) -> None:
    for base, path in (("AB22b", "{X}/sts:SoftwareProvider/sts:ProviderID"),
                       ("AJ24b", "{S}/cac:PartyTaxScheme/cbc:CompanyID"), ("AK25", "{C}/cac:PartyTaxScheme/cbc:CompanyID")):
        for n in c.xp(path):
            dv = n.get("schemeID")
            if n.get("schemeName") == "31" and dv and _text(n).isdigit() and nit_check_digit(_text(n)) != dv:
                c.emit(base, f"{_text(n)}-{dv}, esperado {nit_check_digit(_text(n))}")


@impl("AB27b")
def _software_hash(c: Ctx) -> None:
    pin, sid, code = c.s.get("software_pin"), c.t("{X}/sts:SoftwareProvider/sts:SoftwareID"), c.t("{X}/sts:SoftwareSecurityCode")
    if pin and sid and code and software_security_code(sid, pin, c.t("cbc:ID")) != code:
        c.emit("AB27b")


@impl("AB07a", "AB08a", "AD09a", "AD09b", "AB10a", "AD05b", "AD05c", "AD05d")
def _numbering(c: Ctx) -> None:
    """Autorización de numeración que el propio documento declara (InvoiceControl): fechas, prefijo y rango. Solo factura."""
    ctl = c.xp("{X}/sts:InvoiceControl")
    if not ctl:
        return
    ctl = ctl[0]
    issued = c.issued
    start, end = c.t("sts:AuthorizationPeriod/cbc:StartDate", ctl), c.t("sts:AuthorizationPeriod/cbc:EndDate", ctl)
    if issued and start and str(issued) < start:
        c.emit("AB07a", f"StartDate {start} > IssueDate {issued}")
        c.emit("AD09a", f"IssueDate {issued} < StartDate {start}")
    if issued and end and str(issued) > end:
        c.emit("AB08a", f"EndDate {end} < IssueDate {issued}")
        c.emit("AD09b", f"IssueDate {issued} > EndDate {end}")
    prefix, number = c.t("sts:AuthorizedInvoices/sts:Prefix", ctl), c.t("cbc:ID")
    branch = c.t("{S}/cac:PartyLegalEntity/cac:CorporateRegistrationScheme/cbc:ID")
    if prefix and branch and prefix != branch:
        c.emit("AB10a", f"Prefix {prefix} != {branch}")
    low, high = _d(c.t("sts:AuthorizedInvoices/sts:From", ctl)), _d(c.t("sts:AuthorizedInvoices/sts:To", ctl))
    tail = number[len(prefix):] if number.startswith(prefix) else None
    if low is None or high is None:
        return
    if tail is None or not tail.isdigit():
        c.emit("AD05d", f"{number} no empieza por el prefijo {prefix!r} o no termina en dígitos")
        return
    if Decimal(tail) < low:
        c.emit("AD05b", f"{tail} < {low}")
    if Decimal(tail) > high:
        c.emit("AD05c", f"{tail} > {high}")
    if not low <= Decimal(tail) <= high:
        c.emit("AD05d", f"{tail} fuera de {low}-{high}")


@impl("AD06")
def _cufe(c: Ctx) -> None:
    """CUFE (factura, clave técnica) / CUDE (notas, PIN). La factura de contingencia 03 usa el PIN en lugar de la clave técnica."""
    p = c.p
    if p is None:
        return
    key = c.s.get("software_pin") if (c.pre != "F" or p.type_code == "03") else c.s.get("technical_key")
    if not key or not p.uuid:
        return
    if hashlib.sha384(cufe_preimage(p, key).encode("utf-8")).hexdigest() != p.uuid.lower():
        c.emit("AD06", f"esperado {hashlib.sha384(cufe_preimage(p, key).encode('utf-8')).hexdigest()[:16]}…")


@impl("AD07")
def _destination_environment(c: Ctx) -> None:
    """UUID/@schemeID es el testigo del ambiente al que se envía: si el servicio es otro, el documento se rechaza."""
    env, declared = c.s.get("environment"), c.t("cbc:UUID/@schemeID")
    if env and declared in ("1", "2") and declared != str(env):
        c.emit("AD07", f"schemeID {declared}, servicio de ambiente {env}")


@impl("AD09e")
def _signing_date(c: Ctx) -> None:
    raw = c.t(SIG + "/ds:Object/xades:QualifyingProperties/xades:SignedProperties/xades:SignedSignatureProperties/xades:SigningTime")
    try:
        signed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return                                    # formato inválido: lo juzga la firma (DC24), no el contenido
    if signed.tzinfo is None:
        signed = signed.replace(tzinfo=CO)
    # shortcut: se compara en UTC-5 porque el anexo no dice en qué zona; si la DIAN compara en la zona del SigningTime, cambiar aquí
    if c.issued and signed.astimezone(CO).date() != c.issued:
        c.emit("AD09e", f"IssueDate {c.issued}, SigningTime {raw}")


@impl("AD15b")
def _one_currency(c: Ctx) -> None:
    code = c.t("cbc:DocumentCurrencyCode")
    seen = {n.get("currencyID") for n in c.xp("//*[@currencyID][not(ancestor::ext:UBLExtensions)]")}
    if code and seen - {code}:
        c.emit("AD15b", f"currencyID {sorted(seen)} vs {code}")


@impl("AD16")
def _line_count(c: Ctx) -> None:
    n = _d(c.t("cbc:LineCountNumeric"))
    if n is None or n != len(c.xp("{L}")):
        c.emit("AD16", f"{c.t('cbc:LineCountNumeric') or 'sin LineCountNumeric'} vs {len(c.xp('{L}'))} líneas")


# =============================================================================================== emisor y adquirente (J / K)
SCHEME = "cac:PartyTaxScheme"
LEGAL = "cac:PartyLegalEntity"
FULL_ADDRESS = ["cbc:ID", "cbc:CityName", "cbc:CountrySubentity", "cbc:CountrySubentityCode", "cac:AddressLine/cbc:Line",
                "cac:Country/cbc:IdentificationCode"]


def _party(base: str, top: str, sup: bool) -> None:
    """Reglas comunes del emisor (``AJ``) y del adquirente (``AK``): misma numeración en ambos grupos del anexo."""
    P = top + "/cac:Party"
    spec("grp", base + "01", None, top)
    spec("req", base + ("02a" if sup else "02"), None, top + "/cbc:AdditionalAccountID")
    spec("grp", base + "03", None, P)
    spec("all", base + "08", f"{P}/cac:PhysicalLocation/cac:Address", FULL_ADDRESS)
    if sup:                                           # CAK28/FAK28 solo piden que exista la dirección fiscal (su mensaje es el del grupo)
        spec("all", base + "28", f"{P}/{SCHEME}/cac:RegistrationAddress", FULL_ADDRESS)
    else:
        spec("grp", base + "28", f"{P}/{SCHEME}", "cac:RegistrationAddress")
    for loc, grp, code, name, lang in (("cac:PhysicalLocation/cac:Address", "15", "16", "17", "18"),
                                       (SCHEME + "/cac:RegistrationAddress", "35", "36", "37", "38")):
        a = f"{P}/{loc}"
        spec("grp", base + grp, a, "cac:Country")
        if sup:                                       # el emisor es colombiano; el adquirente puede ser extranjero (lista ISO 3166)
            spec("lit", base + code, a + "/cac:Country", "cbc:IdentificationCode", "CO")
            spec("lit", base + name, a + "/cac:Country", "cbc:Name", "Colombia")
        spec("lit", base + lang, a + "/cac:Country/cbc:Name", "@languageID", "es")
    if sup:
        spec("grp", base + "19", None, f"{P}/{SCHEME}")
    spec("req", base + "20", f"{P}/{SCHEME}", "cbc:RegistrationName")
    if not sup:
        spec("req", base + "21", f"{P}/{SCHEME}", "cbc:CompanyID")
    for sc, (ag, an, dv) in ((SCHEME, ("22", "23", "24a" if sup else "24")), (LEGAL, ("45", "46", "47"))):
        node = f"{P}/{sc}/cbc:CompanyID"
        spec("lit", base + ag, node, "@schemeAgencyID", "195")
        spec("lit", base + an, node, "@schemeAgencyName", AGENCY)
        spec("req", base + dv, node, "@schemeID", cond=_dian_scheme)
    if sup:                                           # el adquirente puede tener cualquier tipo de documento (lista en la caja de herramientas)
        spec("lit", base + "25", f"{P}/{SCHEME}/cbc:CompanyID", "@schemeName", "31")
        spec("lit", base + "48", f"{P}/{LEGAL}/cbc:CompanyID", "@schemeName", "31")
    spec("grp", base + "39", f"{P}/{SCHEME}", "cac:TaxScheme")
    spec("grp", base + "42", None, f"{P}/{LEGAL}")
    spec("req", base + ("43a" if sup else "43"), f"{P}/{LEGAL}", "cbc:RegistrationName")
    if not sup:
        spec("req", base + "44", f"{P}/{LEGAL}", "cbc:CompanyID")


_party("AJ", "cac:AccountingSupplierParty", True)
_party("AK", "cac:AccountingCustomerParty", False)


@impl("AK61", "AK62")
def _customer_document(c: Ctx) -> None:
    if c.t("cac:AccountingCustomerParty/cbc:AdditionalAccountID") != "2":
        return
    ident = c.xp("{C}/cac:PartyIdentification")
    if not ident:
        c.emit("AK61")
    elif not any(_has(n) for n in c.xp("cbc:ID", ident[0])):
        c.emit("AK62")


@impl("CDG01")
def _department_matches_city(c: Ctx) -> None:
    for a in c.xp("//*[cbc:ID and cbc:CountrySubentityCode and cac:Country/cbc:IdentificationCode='CO'][not(ancestor::ext:UBLExtensions)]"):
        city, dept = c.t("cbc:ID", a), c.t("cbc:CountrySubentityCode", a)
        if city.isdigit() and dept.isdigit() and city[:2] != dept.zfill(2):
            c.emit("CDG01", f"municipio {city}, departamento {dept}")
            return


# ===================================================================================== pago, descuentos, tasa de cambio, anticipos
spec("grp", "AN01", None, "cac:PaymentMeans")
spec("req", "AN04", "cac:PaymentMeans[cbc:ID='2']", "cbc:PaymentDueDate")
spec("req", "BD02@F", "cac:PrepaidPayment", "cbc:ID")
spec("req", "BD05@F", "cac:PrepaidPayment", "cbc:ReceivedDate")
spec("in", "AQ03", "cac:AllowanceCharge", "cbc:ChargeIndicator", ("true", "false"))
spec("in", "BE03", "{L}/cac:AllowanceCharge", "cbc:ChargeIndicator", ("true", "false"))
spec("req", "AQ04", "cac:AllowanceCharge[cbc:ChargeIndicator='false']", "cbc:AllowanceChargeReasonCode")
spec("req", "AQ05", "cac:AllowanceCharge", "cbc:AllowanceChargeReason")


@impl("AQ06", "BE05", "AQ07", "BE06")
def _allowances(c: Ctx) -> None:
    for glb, pct, amt in (("cac:AllowanceCharge", "AQ06", "AQ07"), ("{L}/cac:AllowanceCharge", "BE05", "BE06")):
        for n in c.xp(glb):
            m, a, b = c.num("cbc:MultiplierFactorNumeric", n), c.num("cbc:Amount", n), c.num("cbc:BaseAmount", n)
            if m is not None and m > 100:
                c.emit(pct, f"MultiplierFactorNumeric {m}")
            if c.t("cbc:ChargeIndicator", n) == "false" and a is not None and b is not None and a > b + TOL:
                c.emit(amt, f"Amount {a} > BaseAmount {b}")


@impl("AR01", "AR02", "AR03", "AR04", "AR05", "AR06", "AR07")
def _exchange_rate(c: Ctx) -> None:
    cur = c.t("cbc:DocumentCurrencyCode")
    rate = c.xp("cac:PaymentExchangeRate")
    if cur and cur != "COP" and not rate:
        c.emit("AR01", f"DocumentCurrencyCode {cur} sin PaymentExchangeRate")
    for r in rate[:1]:
        for base, path, want in (("AR02", "cbc:SourceCurrencyCode", cur), ("AR03", "cbc:SourceCurrencyBaseRate", Decimal(1)),
                                 ("AR04", "cbc:TargetCurrencyCode", "COP"), ("AR05", "cbc:TargetCurrencyBaseRate", Decimal(1))):
            got = c.t(path, r)
            if (_d(got) != want) if isinstance(want, Decimal) else (got != want):
                c.emit(base, f"{path}: {got!r}")
        if not c.t("cbc:CalculationRate", r) or (c.num("cbc:CalculationRate", r) or Decimal(0)) <= 0:
            c.emit("AR06")
        if not c.t("cbc:Date", r):
            c.emit("AR07")


@impl("BD03@F")
def _prepaid_not_above_total(c: Ctx) -> None:
    pay = c.total("PayableAmount")
    for n in c.xp("cac:PrepaidPayment"):
        paid = c.num("cbc:PaidAmount", n)
        if paid is not None and pay is not None and paid > pay + TOL:
            c.emit("BD03@F", f"PaidAmount {paid} > PayableAmount {pay}")


# ======================================================================================================== impuestos y totales
def _schemes(c: Ctx, node, tag: str) -> list[str]:
    return [c.t("cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme/cbc:ID", t) for t in c.xp(f"cac:{tag}", node)]


@impl("AS01a", "AS01b", "AT01", "AX01")
def _one_total_per_tax(c: Ctx) -> None:
    head = [s for s in _schemes(c, c.root, "TaxTotal") if s]
    line = {s for ln in c.xp("{L}") for s in _schemes(c, ln, "TaxTotal") if s}
    if len(head) != len(set(head)) or line - set(head):
        c.emit("AS01a", f"cabecera {head}, líneas {sorted(line)}")
    if {s for s in head if s in ("01", "04")} - line:
        c.emit("AS01b", f"tributos de cabecera {head} sin línea")
    held = _schemes(c, c.root, "WithholdingTaxTotal")
    if len(held) != len(set(held)):
        c.emit("AT01", f"{held}")
    for ln in c.xp("{L}"):
        s = _schemes(c, ln, "TaxTotal")
        if len(s) != len(set(s)):
            c.emit("AX01", f"{s}")


def _tax_sums(c: Ctx, scope, tag: str, total_base: str, subtotal_base: str) -> None:
    """TaxAmount = suma de subtotales y subtotal = base × tarifa (tolerancia 2.00; 5.00 en el IVA)."""
    for t in c.xp(f"cac:{tag}", scope):
        subs = c.xp("cac:TaxSubtotal", t)
        amount = c.num("cbc:TaxAmount", t)
        iva = any(c.t("cac:TaxCategory/cac:TaxScheme/cbc:ID", s) == "01" for s in subs)
        if amount is not None and subs and not _near(amount, sum((c.num("cbc:TaxAmount", s) or Decimal(0) for s in subs), Decimal(0)),
                                                     TOL_IVA if iva else TOL):
            c.emit(total_base, f"TaxAmount {amount}")
        for s in subs:
            base_, pct, tax = c.num("cbc:TaxableAmount", s), c.num("cac:TaxCategory/cbc:Percent", s), c.num("cbc:TaxAmount", s)
            if c.xp("cac:TaxCategory/cbc:PerUnitAmount", s) or base_ is None or pct is None or tax is None:
                continue                                  # tarifa nominal (por unidad) o dato faltante: otras reglas
            scheme = c.t("cac:TaxCategory/cac:TaxScheme/cbc:ID", s)
            if not _near(base_ * pct / 100, tax, TOL_IVA if scheme == "01" else TOL):
                c.emit(subtotal_base, f"{scheme}: {base_} x {pct}% != {tax}")


@impl("AS02", "AS07", "AT02", "AT07", "AX02", "AX07", "AY02", "AY07")
def _taxes(c: Ctx) -> None:
    _tax_sums(c, c.root, "TaxTotal", "AS02", "AS07")
    _tax_sums(c, c.root, "WithholdingTaxTotal", "AT02", "AT07")
    for ln in c.xp("{L}"):
        _tax_sums(c, ln, "TaxTotal", "AX02", "AX07")
        _tax_sums(c, ln, "WithholdingTaxTotal", "AY02", "AY07")


spec("grp", "AS04", "cac:TaxTotal", "cac:TaxSubtotal")
spec("req", "AS05", "cac:TaxTotal/cac:TaxSubtotal", "cbc:TaxableAmount")
spec("grp", "AS15", "cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory", "cac:TaxScheme")
spec("grp", "AS13", "cac:TaxTotal/cac:TaxSubtotal", "cac:TaxCategory")
spec("grp", "AX13", "{L}/cac:TaxTotal/cac:TaxSubtotal", "cac:TaxCategory")
spec("grp", "AX15", "{L}/cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory", "cac:TaxScheme")
spec("req", "AX05", "{L}/cac:TaxTotal/cac:TaxSubtotal", "cbc:TaxableAmount")
spec("req", "AT05", "cac:WithholdingTaxTotal/cac:TaxSubtotal", "cbc:TaxableAmount")
spec("grp", "AT11", "cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory", "cac:TaxScheme")
spec("grp", "AY04", "{L}/cac:WithholdingTaxTotal", "cac:TaxSubtotal")
spec("req", "AY05", "{L}/cac:WithholdingTaxTotal/cac:TaxSubtotal", "cbc:TaxableAmount")
spec("grp", "AY09", "{L}/cac:WithholdingTaxTotal/cac:TaxSubtotal", "cac:TaxCategory")
spec("grp", "AY11", "{L}/cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory", "cac:TaxScheme")
# documentos referenciados (la factura de contingencia 03 debe traer el documento de papel) y dirección de entrega
spec("grp", "AI01", None, "cac:AdditionalDocumentReference", cond=lambda n: _text(n.find("cbc:InvoiceTypeCode", NSP)) == "03")
spec("req", "AI02", "cac:AdditionalDocumentReference", "cbc:ID")
spec("req", "AI03", "cac:AdditionalDocumentReference", "cbc:UUID")
spec("in", "AI04", "cac:AdditionalDocumentReference/cbc:UUID", "@schemeName", ("CUFE-SHA384", "CUDE-SHA384"))
spec("req", "AI05", "cac:AdditionalDocumentReference[/*/cbc:InvoiceTypeCode='03']", "cbc:IssueDate")
spec("grp", "AM09", "cac:Delivery/cac:DeliveryAddress", "cac:AddressLine")
spec("req", "AM10", "cac:Delivery/cac:DeliveryAddress/cac:AddressLine", "cbc:Line")
spec("grp", "AM11", "cac:Delivery/cac:DeliveryAddress", "cac:Country")
spec("grp", "AU01", None, "{T}")
spec("req", "AU02", None, "{T}/cbc:LineExtensionAmount")
spec("req", "AU06", None, "{T}/cbc:TaxInclusiveAmount")
spec("req", "AU14", None, "{T}/cbc:PayableAmount")
spec("grp", "AV01", None, "{L}")


@impl("AU02", "AU04", "AU06", "AU08", "AU10", "AU12", "AU14")
def _totals(c: Ctx) -> None:
    ext, exc, inc, pay = (c.total(n) for n in ("LineExtensionAmount", "TaxExclusiveAmount", "TaxInclusiveAmount", "PayableAmount"))
    lines = [c.num("cbc:LineExtensionAmount", ln) or Decimal(0) for ln in c.xp("{L}")]
    if ext is not None and not _near(ext, sum(lines, Decimal(0))):
        c.emit("AU02", f"LineExtensionAmount {ext}, suma de líneas {sum(lines, Decimal(0))}")
    allow = c.total("AllowanceTotalAmount")
    charge = c.total("ChargeTotalAmount")
    prepaid = c.total("PrepaidAmount")
    heads = [_d(_text(n)) or Decimal(0) for n in c.xp("cac:TaxTotal/cbc:TaxAmount")]
    if ext is not None and inc is not None and not _near(inc, ext + sum(heads, Decimal(0))):
        c.emit("AU06", f"TaxInclusiveAmount {inc}, esperado {ext + sum(heads, Decimal(0))}")
    glob = c.xp("cac:AllowanceCharge")
    subs = [c.xp("cac:TaxTotal/cac:TaxSubtotal", ln) for ln in c.xp("{L}")]
    # shortcut: el anexo no da la fórmula de TaxExclusiveAmount; solo se evalúa el caso sin descuentos globales y con un tributo por línea, cuando el anexo aclare se completa
    if exc is not None and not glob and all(len(s) <= 1 for s in subs):
        base_ = sum((c.num("cbc:TaxableAmount", s[0]) or Decimal(0) for s in subs if s), Decimal(0))
        # El anexo dice «todas las líneas»; la práctica del mercado excluye las líneas sin tributo (excluidas/exentas, cuota 0).
        # Se aceptan las dos lecturas hasta que el set de pruebas de la DIAN con una línea exenta diga cuál aplica.
        taxed = sum((c.num("cbc:TaxableAmount", s[0]) or Decimal(0) for s in subs if s and (c.num("cbc:TaxAmount", s[0]) or Decimal(0))),
                    Decimal(0))
        if not _near(exc, base_) and not _near(exc, taxed):
            c.emit("AU04", f"TaxExclusiveAmount {exc}, suma de bases {base_} (solo líneas con tributo: {taxed})")
    for base, tot, items in (("AU08", allow, "false"), ("AU10", charge, "true")):
        if tot is not None:
            s = sum((c.num("cbc:Amount", n) or Decimal(0) for n in c.xp(f"cac:AllowanceCharge[cbc:ChargeIndicator='{items}']")), Decimal(0))
            if not _near(tot, s):
                c.emit(base, f"{tot} vs suma {s}")
    if prepaid is not None:
        s = sum((c.num("cbc:PaidAmount", n) or Decimal(0) for n in c.xp("cac:PrepaidPayment")), Decimal(0))
        if not _near(prepaid, s):
            c.emit("AU12", f"{prepaid} vs suma {s}")
    elif inc is not None and pay is not None and not c.xp("cac:PrepaidPayment"):
        want = inc - (allow or Decimal(0)) + (charge or Decimal(0))
        if not _near(pay, want):
            c.emit("AU14", f"PayableAmount {pay}, esperado {want}")


# ================================================================================================================= líneas
spec("req", "AZ02", "{L}/cac:Item", "cbc:Description")
spec("grp", "AZ01", "{L}", "cac:Item")
spec("grp", "AZ09", "{L}/cac:Item", "cac:StandardItemIdentification")
spec("req", "AZ10", "{L}/cac:Item/cac:StandardItemIdentification", "cbc:ID")
spec("grp", "BB01", "{L}", "cac:Price")
spec("req", "BB02", "{L}/cac:Price", "cbc:PriceAmount")
spec("req", "BB04", "{L}/cac:Price", "cbc:BaseQuantity")
spec("req", "AV04a", "{L}", "{Q}")


@impl("AV02a", "AV02b", "AV04b", "AV06", "AZ14@F")
def _lines(c: Ctx) -> None:
    ids = [c.t("cbc:ID", ln) for ln in c.xp("{L}")]
    if any(not i for i in ids) or len(ids) != len(set(ids)):
        c.emit("AV02a", f"ID de línea {ids}")
    if ids != [str(i) for i in range(1, len(ids) + 1)]:
        c.emit("AV02b", f"ID de línea {ids}")
    for ln in c.xp("{L}"):
        q, price, base_q, amount = c.num("{Q}", ln), c.num("cac:Price/cbc:PriceAmount", ln), c.num("cac:Price/cbc:BaseQuantity", ln), \
            c.num("cbc:LineExtensionAmount", ln)
        if q is not None and q <= 0:
            c.emit("AV04b", f"{q}")
        if None in (q, price, base_q, amount) or base_q == 0:
            continue
        net = lambda flag: sum((c.num("cbc:Amount", a) or Decimal(0) for a in c.xp(f"cac:AllowanceCharge[cbc:ChargeIndicator='{flag}']", ln)),  # noqa: E731
                               Decimal(0))
        want = q * price / base_q - net("false") + net("true")
        if c.xp("cac:PricingReference", ln):
            want = Decimal(0)                          # muestra o regalo comercial: el valor de la línea es cero
        if not _near(amount, want):
            c.emit("AV06", f"línea {c.t('cbc:ID', ln)}: {amount}, esperado {want.quantize(CENTS)}")
        for sid in c.xp("cac:Item/cac:StandardItemIdentification/cbc:ID[@schemeID='010']", ln):
            if sid.get("schemeAgencyID") != "9":
                c.emit("AZ14@F", f"schemeID 010 con schemeAgencyID {sid.get('schemeAgencyID')!r}")


@impl("VLR01")
def _positive(c: Ctx) -> None:
    # shortcut: un solo hallazgo por documento (no lista cada valor negativo); suficiente porque el mensaje oficial no dice cuál
    for n in c.xp("//*[@currencyID or local-name()='Percent' or local-name()='MultiplierFactorNumeric']"
                  "[not(ancestor::ext:UBLExtensions)][not(local-name()='PayableRoundingAmount')]"):
        v = _d(_text(n))
        if v is not None and v < 0:
            c.emit("VLR01", f"{etree.QName(n).localname} = {v}")
            return


# ================================================================================================ notas: referencias y periodo
def _custom(n) -> str:
    return _text(n.find("cbc:CustomizationID", NSP))


_kind = lambda n: etree.QName(n).localname                       # noqa: E731
spec("grp", "BF01@CD", None, "cac:DiscrepancyResponse", cond=lambda n: _custom(n) == {"CreditNote": "20", "DebitNote": "30"}.get(_kind(n)))
spec("req", "AE02", "cac:InvoicePeriod", "cbc:StartDate")
spec("req", "AE04", "cac:InvoicePeriod", "cbc:EndDate")
spec("req", "AE03", "cac:InvoicePeriod", "cbc:StartTime")
spec("req", "AE05", "cac:InvoicePeriod", "cbc:EndTime")
spec("req", "BF02@CD", "cac:DiscrepancyResponse", "cbc:ReferenceID")
spec("req", "BF03@CD", "cac:DiscrepancyResponse", "cbc:ResponseCode")
spec("req", "BF04@CD", "cac:DiscrepancyResponse", "cbc:Description")
spec("grp", "BG02@CD", "cac:BillingReference", "cac:InvoiceDocumentReference")
spec("req", "BG03@CD", "cac:BillingReference/cac:InvoiceDocumentReference", "cbc:ID")
spec("req", "BG04@CD", "cac:BillingReference/cac:InvoiceDocumentReference", "cbc:UUID")
spec("lit", "BG05@CD", "cac:BillingReference/cac:InvoiceDocumentReference/cbc:UUID", "@schemeName", "CUFE-SHA384")
for _b in ("BF03@CD", "BF04@CD"):                    # la lista de códigos de la nota (13.2.4/13.2.5) no está en el anexo: solo presencia
    PARTIAL[_b] = "solo que se informe; que corresponda a la lista de conceptos está en la caja de herramientas"


@impl("BG01@CD", "BG06@CD", "BF03a@CD")
def _note_reference(c: Ctx) -> None:
    if c.pre == "F":
        return
    ref = c.xp("cac:BillingReference/cac:InvoiceDocumentReference")
    if c.custom in ("20", "30") and not c.xp("cac:BillingReference"):
        c.emit("BG01@CD", f"CustomizationID {c.custom} sin BillingReference")
    if ref and c.issued:
        try:
            if date.fromisoformat(c.t("cbc:IssueDate", ref[0])) > c.issued:
                c.emit("BG06@CD", f"factura referenciada {c.t('cbc:IssueDate', ref[0])} > nota {c.issued}")
        except ValueError:
            pass
    if c.custom == "22" and c.t("cac:DiscrepancyResponse/cbc:ResponseCode") == "2":
        c.emit("BF03a@CD")
