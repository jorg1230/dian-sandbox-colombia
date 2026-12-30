"""Reglas oficiales de los eventos (ApplicationResponse: acuse, reclamo, recibo, aceptación) — anexo 1.9, series AA* y LGC*.

``check(parsed, root, ctx, pin)`` devuelve hallazgos con el código y el mensaje de ``rules.json``. No se comprueba lo que depende del RUT, de
autorizaciones o mandatos de la DIAN ni el plazo en días hábiles de la aceptación (LGC06, y los «3 días hábiles» de LGC14).
"""
from __future__ import annotations

import hashlib

from . import finding
from ..ubl import NS, nit_check_digit, software_security_code
from .lists import tables

DIAN_NIT = "800197268"
EXT = "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/sts:DianExtensions"
SENDER = "cac:SenderParty/cac:PartyTaxScheme"
RECEIVER = "cac:ReceiverParty/cac:PartyTaxScheme"
RESPONSE = "cac:DocumentResponse/cac:Response"
REF = "cac:DocumentResponse/cac:DocumentReference"
PERSON = "cac:DocumentResponse/cac:IssuerParty/cac:Person"

#: regla -> literal que debe traer la ruta
LITERALS = {
    "AAB14": (EXT + "/sts:InvoiceSource/cbc:IdentificationCode", "CO"),
    "AAB15": (EXT + "/sts:InvoiceSource/cbc:IdentificationCode/@listAgencyID", "6"),
    "AAB23": (EXT + "/sts:SoftwareProvider/sts:ProviderID/@schemeName", "31"),
    "AAB31": (EXT + "/sts:AuthorizationProvider/sts:AuthorizationProviderID", DIAN_NIT),
    "AAB35": (EXT + "/sts:AuthorizationProvider/sts:AuthorizationProviderID/@schemeName", "31"),
    "AAD01": ("cbc:UBLVersionID", "UBL 2.1"),
    "AAD03": ("cbc:ProfileID", "DIAN 2.1: ApplicationResponse de la Factura Electrónica de Venta"),
    "AAD08": ("cbc:UUID/@schemeName", "CUDE-SHA384"),
}
#: regla -> ruta que debe venir con contenido
REQUIRED = {
    "AAB19a": EXT + "/sts:SoftwareProvider/sts:ProviderID", "AAB22a": EXT + "/sts:SoftwareProvider/sts:ProviderID/@schemeID",
    "AAB24a": EXT + "/sts:SoftwareProvider/sts:SoftwareID", "AAB27a": EXT + "/sts:SoftwareSecurityCode",
    "AAB36": EXT + "/sts:QRCode", "AAD02": "cbc:CustomizationID", "AAD05a": "cbc:ID", "AAD09": "cbc:IssueDate", "AAD10": "cbc:IssueTime",
    "AAF03": SENDER + "/cbc:RegistrationName", "AAF04": SENDER + "/cbc:CompanyID", "AAF09": SENDER + "/cac:TaxScheme",
    "AAG03": RECEIVER + "/cbc:RegistrationName", "AAG04": RECEIVER + "/cbc:CompanyID", "AAG09": RECEIVER,
}
#: ``literal`` del ProfileID: los programas escriben también sin «la»
PROFILES = ("DIAN 2.1: ApplicationResponse de la Factura Electrónica de Venta",
            "DIAN 2.1: ApplicationResponse de Factura Electrónica de Venta")


def check(parsed, root, ctx: dict, pin: str) -> list:
    out: dict = {}

    def xp(path):
        return root.xpath(path, namespaces=NS)

    def t(path):
        nodes = xp(path)
        if not nodes:
            return ""
        return (nodes[0] if isinstance(nodes[0], str) else nodes[0].text or "").strip()

    def emit(rule, detail=""):
        out.setdefault(rule, finding(rule, detail))

    for rule, (path, want) in LITERALS.items():
        if t(path) not in (PROFILES if rule == "AAD03" else (want,)):
            emit(rule, f"{path}: {t(path)!r}")
    for rule, path in REQUIRED.items():
        nodes = xp(path)
        if not nodes or not (t(path) or (not isinstance(nodes[0], str) and len(nodes[0]))):
            emit(rule, path)
    for rule, path in (("AAB03", EXT), ("AAC03", "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature")):
        if len(xp(path)) > 1:
            emit(rule)
    if not xp("ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature"):
        emit("AAC01")

    number, uuid = t("cbc:ID"), t("cbc:UUID")
    for rule, path in (("AAB22b", EXT + "/sts:SoftwareProvider/sts:ProviderID"), ("AAB34", EXT + "/sts:AuthorizationProvider/sts:AuthorizationProviderID")):
        value, dv = t(path), t(path + "/@schemeID")
        if value.isdigit() and dv != nit_check_digit(value):
            emit(rule, f"{value}-{dv}")
    for missing, wrong, scheme, party in (("AAF07a", "AAF07b", "AAF08", SENDER), ("AAG07a", "AAG07b", "AAG08", RECEIVER)):
        value = t(party + "/cbc:CompanyID")
        dv = t(party + "/cbc:CompanyID/@schemeID")
        kind = t(party + "/cbc:CompanyID/@schemeName")
        if kind == "31" and not dv:
            emit(missing)
        elif kind == "31" and value.isdigit() and dv != nit_check_digit(value):
            emit(wrong, f"{value}-{dv}, esperado {nit_check_digit(value)}")
        if kind not in tables()["tipo_id"]:
            emit(scheme, f"schemeName {kind!r}")

    if t("cbc:ProfileExecutionID") not in ("1", "2"):
        emit("AAD04")
    if t("cbc:UUID/@schemeID") != t("cbc:ProfileExecutionID"):
        emit("AAD07", "UUID/@schemeID distinto de ProfileExecutionID")
    software = t(EXT + "/sts:SoftwareProvider/sts:SoftwareID")
    if pin and software and t(EXT + "/sts:SoftwareSecurityCode") not in ("", software_security_code(software, pin, number)):
        emit("AAB27b")

    code = t(RESPONSE + "/cbc:ResponseCode")
    if not code or code not in ("030", "031", "032", "033", "034") and code not in EXTRA_CODES:
        emit("AAH03", f"{code!r}")
    if not t(RESPONSE + "/cbc:Description"):
        emit("AAH04")
    if pin and uuid and uuid.lower() != cude(parsed, root, pin):
        emit("AAD06", f"esperado {cude(parsed, root, pin)[:16]}…")
    signed = t("//*[local-name()='SigningTime']")
    if signed and t("cbc:IssueDate") and signed[:10] != t("cbc:IssueDate"):
        emit("AAD09e", f"IssueDate {t('cbc:IssueDate')}, SigningTime {signed}")
    if code == "034" and not t("cbc:Note"):
        emit("AAD11a")
    if code == "031" and not t(RESPONSE + "/cbc:ResponseCode/@listID"):
        emit("AAH10")

    if code in ("030", "032"):                       # quién recibió la factura o el bien
        if not xp(PERSON):
            emit("AAH11")
            emit("AAH12")
        else:
            for rule, path in (("AAH13", "/cbc:ID"), ("AAH15", "/cbc:FirstName"), ("AAH16", "/cbc:FamilyName")):
                if not t(PERSON + path):
                    emit(rule)
            kind, value, dv = t(PERSON + "/cbc:ID/@schemeName"), t(PERSON + "/cbc:ID"), t(PERSON + "/cbc:ID/@schemeID")
            if kind and kind not in tables()["tipo_id"]:
                emit("AAH19", f"schemeName {kind!r}")
            if kind == "31" and value.isdigit() and dv != nit_check_digit(value):
                emit("AAH14", f"{value}-{dv}")

    referenced = t(REF + "/cbc:UUID")
    if referenced and t(REF + "/cbc:UUID/@schemeName") != "CUFE-SHA384":
        emit("AAH08")
    found = ctx["accepted_by_uuid"](referenced) if referenced else None
    if found:
        if t(REF + "/cbc:ID") != found["number"]:
            emit("AAH06", f"{t(REF + '/cbc:ID')!r} frente a {found['number']!r}")
        if found["kind"] == "invoice" and t(REF + "/cbc:DocumentTypeCode") not in ("01", "02", "03", "04"):
            emit("AAH09")

    if referenced:                                   # LGC: el orden de los eventos sobre una misma factura
        had = lambda c: ctx["has_event"](referenced, c)      # noqa: E731
        if had(code):
            emit("LGC01")
        rules = {"031": (("LGC02", had("033") or had("034")), ("LGC03", not (had("030") and had("032")))),
                 "032": (("LGC09", not had("030")),),
                 "033": (("LGC04", had("031")), ("LGC07", had("034")), ("LGC12", not had("032")), ("LGC13", not had("030"))),
                 "034": (("LGC04", had("031")), ("LGC05", had("033")), ("LGC14", not had("032")))}
        for rule, broken in rules.get(code, ()):
            if broken:
                emit(rule)
    return list(out.values())


#: códigos de RADIAN y de la DIAN que también son eventos válidos (tabla 13.1.6 y anexo RADIAN)
EXTRA_CODES = ("02", "04", "035", "036", "037", "038", "039", "040", "041", "042", "043", "044", "045", "046", "047", "048", "049")


def cude_preimage(parsed, root, pin: str) -> str:
    """Numeral 11.5: Num_DE + Fec_Emi + Hor_Emi + NitFE + DocAdq + ResponseCode + ID + DocumentTypeCode + Software-PIN."""
    def t(path):
        nodes = root.xpath(path, namespaces=NS)
        return (nodes[0].text or "").strip() if nodes else ""

    return "".join([t("cbc:ID"), t("cbc:IssueDate"), t("cbc:IssueTime"), t(SENDER + "/cbc:CompanyID"), t(RECEIVER + "/cbc:CompanyID"),
                    t(RESPONSE + "/cbc:ResponseCode"), t(REF + "/cbc:ID"), t(REF + "/cbc:DocumentTypeCode"), pin])


def cude(parsed, root, pin: str) -> str:
    return hashlib.sha384(cude_preimage(parsed, root, pin).encode("utf-8")).hexdigest()
