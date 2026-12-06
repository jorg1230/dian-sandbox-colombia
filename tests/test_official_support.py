"""Documento soporte (DS) y su nota de ajuste (NAS) frente al Anexo Técnico 1.1: cada regla aplicada tiene una prueba que falla y otra que pasa.

Los XML de Odoo (tests/fixtures/odoo/support_*.xml) no se tocan: se corrigen en memoria (``corrected``), se completan con los grupos opcionales
(``rich``: descuentos, cargos, tasa de cambio, retenciones, referencias, segunda línea) y se rehacen sus hashes con un PIN conocido (``seal``).
Ese documento «de oro» debe dar cero hallazgos; cada regla se prueba rompiéndolo en el punto exacto que dice el anexo.
"""
import copy
import hashlib
import re
from pathlib import Path

import pytest
from lxml import etree

from sandbox import ubl
from sandbox.official import support
from sandbox.ubl import NS, nit_check_digit

FIXTURES = Path(__file__).parent / "fixtures" / "odoo"
DS, NAS = "support_document", "support_adjustment"
PIN, SOFTWARE_ID = "12345", "450d65d9-bc21-486c-80e7-78208faf1162"
SETTINGS = {"support_software_id": SOFTWARE_ID, "support_software_pin": PIN}
SNO = "cac:AccountingSupplierParty/cac:Party"
ABS = "cac:AccountingCustomerParty/cac:Party"
DIAN = "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/*[local-name()='DianExtensions']"
INVOICE_CONTROL = DIAN + "/*[local-name()='InvoiceControl']"
COP = {"currencyID": "COP"}


# ------------------------------------------------------------------------------------------------ utilidades de XML
def at(root, rel, i=0):
    return root.xpath(rel, namespaces=NS)[i]


def put(root, rel, text, i=0):
    at(root, rel, i).text = text


def attr(root, rel, name, value, i=0):
    at(root, rel, i).set(name, value)


def drop(root, rel, i=0):
    node = at(root, rel, i)
    node.getparent().remove(node)


def dup(root, rel, i=0):
    node = at(root, rel, i)
    node.getparent().append(copy.deepcopy(node))


def build(tag, text=None, attrs=None, kids=()):
    pfx, local = tag.split(":")
    el = etree.Element("{%s}%s" % (NS[pfx], local), attrib=attrs or {})
    el.text = text
    el.extend(build(*kid) for kid in kids)
    return el


def add(parent, tag, text=None, attrs=None, kids=(), index=None):
    el = build(tag, text, attrs, kids)
    parent.insert(len(parent) if index is None else index, el)
    return el


def line_tag(name):
    return "cac:CreditNoteLine" if name == NAS else "cac:InvoiceLine"


# ------------------------------------------------------------------------------------------------ documentos de oro
def corrected(name):
    """El XML de Odoo con los defectos que el anexo rechaza ya corregidos (NIT con DV, dirección completa, agencia de UNSPSC...)."""
    root = etree.fromstring((FIXTURES / f"{name}.xml").read_bytes())
    comp = at(root, SNO + "/cac:PartyTaxScheme/cbc:CompanyID")
    comp.set("schemeName", "31")
    comp.set("schemeID", nit_check_digit(comp.text))
    address = at(root, SNO + "/cac:PhysicalLocation/cac:Address")
    add(address, "cbc:PostalZone", "130001", index=2)
    add(address, "cbc:CountrySubentity", "Bolívar", index=3)
    for node in root.xpath("//cac:Item/cac:StandardItemIdentification/cbc:ID", namespaces=NS):
        node.set("schemeAgencyID", "10")
    if name == DS:
        put(root, INVOICE_CONTROL + "/*[local-name()='AuthorizationPeriod']/cbc:EndDate", "2099-12-31")
    else:
        at(root, "cbc:ProfileID").text += " "                                   # el literal oficial de NSAD03 termina en un espacio
    return seal(root)


def seal(root):
    """Rehace huella del software, CUDS y QR con un PIN conocido (el de Odoo no se conoce): se calculan con ``ubl``, no con el módulo bajo prueba."""
    parsed, _, _ = ubl.parse(etree.tostring(root))
    number = parsed.number
    put(root, DIAN + "/*[local-name()='SoftwareProvider']/*[local-name()='SoftwareID']", SOFTWARE_ID)
    put(root, DIAN + "/*[local-name()='SoftwareSecurityCode']", ubl.software_security_code(SOFTWARE_ID, PIN, number))
    uuid = hashlib.sha384(ubl.cufe_preimage(parsed, PIN, support=True).encode()).hexdigest()
    put(root, "cbc:UUID", uuid)
    qr = [f"NumDS: {number}", f"FecDS: {parsed.issue_date}", f"HorDS: {parsed.issue_time}", f"NumSNO: {parsed.issuer_nit}",
          f"DocABS: {parsed.customer_id}", f"ValDS: {parsed.line_extension}", f"ValIva: {parsed.tax_iva}", f"ValTolDS: {parsed.payable}",
          f"CUDS: {uuid}", "https://catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey=" + uuid]
    put(root, DIAN + "/*[local-name()='QRCode']", "\n".join(qr))
    return root


def tax_total(tag, scheme, name, base, percent, amount, total=None):
    return (tag, None, {}, [("cbc:TaxAmount", total or amount, COP),
                            ("cac:TaxSubtotal", None, {}, [("cbc:TaxableAmount", base, COP), ("cbc:TaxAmount", amount, COP),
                                                           ("cac:TaxCategory", None, {}, [("cbc:Percent", percent),
                                                                                        ("cac:TaxScheme", None, {}, [("cbc:ID", scheme), ("cbc:Name", name)])])])])


def rich(name):
    """``corrected`` + dos descuentos y cargos de documento, tasa de cambio, retenciones, referencia y una segunda línea con descuento."""
    root, nas = corrected(name), name == NAS
    line_name = line_tag(name)
    first = at(root, line_name)
    second = copy.deepcopy(first)
    first.addnext(second)
    put(second, "cbc:ID", "2")
    put(second, "cbc:CreditedQuantity" if nas else "cbc:InvoicedQuantity", "1.000000")
    put(second, "cbc:LineExtensionAmount", "18000.00")
    put(second, "cac:TaxTotal/cbc:TaxAmount", "3420.00")
    put(second, "cac:TaxTotal/cac:TaxSubtotal/cbc:TaxableAmount", "18000.00")
    put(second, "cac:TaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "3420.00")
    put(second, "cac:Item/cbc:Description", "product_b")
    put(second, "cac:Price/cbc:PriceAmount", "20000.00")
    index = list(second).index(at(second, "cbc:FreeOfChargeIndicator")) + 1
    add(second, "cac:AllowanceCharge", kids=[("cbc:ID", "1"), ("cbc:ChargeIndicator", "false"), ("cbc:AllowanceChargeReason", "Descuento comercial"),
                                             ("cbc:MultiplierFactorNumeric", "10.00"), ("cbc:Amount", "2000.00", COP), ("cbc:BaseAmount", "20000.00", COP)],
        index=index)
    put(root, "cbc:LineCountNumeric", "2")
    before = list(root).index(at(root, "cac:TaxTotal"))
    add(root, "cac:AllowanceCharge", kids=[("cbc:ID", "1"), ("cbc:ChargeIndicator", "false"), ("cbc:AllowanceChargeReasonCode", "01"),
                                           ("cbc:AllowanceChargeReason", "Descuento condicionado"), ("cbc:MultiplierFactorNumeric", "5.00"),
                                           ("cbc:Amount", "5000.00", COP), ("cbc:BaseAmount", "100000.00", COP)], index=before)
    add(root, "cac:AllowanceCharge", kids=[("cbc:ID", "2"), ("cbc:ChargeIndicator", "true"), ("cbc:AllowanceChargeReason", "Cargo por flete"),
                                           ("cbc:MultiplierFactorNumeric", "2.00"), ("cbc:Amount", "2000.00", COP), ("cbc:BaseAmount", "100000.00", COP)],
        index=before + 1)
    rates = [("cbc:SourceCurrencyCode", "COP"), ("cbc:SourceCurrencyBaseRate", "1.00"), ("cbc:TargetCurrencyCode", "COP"),
             ("cbc:TargetCurrencyBaseRate", "1.00"), ("cbc:CalculationRate", "1.00"), ("cbc:Date", "2026-12-06")]
    add(root, "cac:PaymentExchangeRate", kids=rates, index=before + 2)
    if not nas:
        add(root, "cac:PaymentAlternativeExchangeRate", kids=rates, index=before + 3)
    put(root, "cac:TaxTotal/cbc:TaxAmount", "22420.00")
    put(root, "cac:TaxTotal/cac:TaxSubtotal/cbc:TaxableAmount", "118000.00")
    put(root, "cac:TaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "22420.00")
    total = at(root, "cac:LegalMonetaryTotal")
    put(total, "cbc:LineExtensionAmount", "118000.00")
    put(total, "cbc:TaxExclusiveAmount", "118000.00")
    put(total, "cbc:TaxInclusiveAmount", "140420.00")
    put(total, "cbc:PayableAmount", "137420.00")
    inclusive = list(total).index(at(total, "cbc:TaxInclusiveAmount")) + 1
    add(total, "cbc:AllowanceTotalAmount", "5000.00", COP, index=inclusive)
    add(total, "cbc:ChargeTotalAmount", "2000.00", COP, index=inclusive + 1)
    if nas:
        return seal(root)
    for ln, base, amount in ((first, "100000.00", "3500.00"), (second, "18000.00", "630.00")):
        ln.insert(list(ln).index(at(ln, "cac:TaxTotal")) + 1, build(*tax_total("cac:WithholdingTaxTotal", "06", "ReteRenta", base, "3.50", amount)))
    root.insert(list(root).index(at(root, "cac:TaxTotal")) + 1,
                build(*tax_total("cac:WithholdingTaxTotal", "06", "ReteRenta", "118000.00", "3.50", "4130.00")))
    add(root, "cac:BillingReference", kids=[("cac:CreditNoteDocumentReference", None, {}, [
        ("cbc:ID", "NAS2595990"), ("cbc:UUID", "a" * 96, {"schemeName": "CUDS-SHA384"}), ("cbc:IssueDate", "2026-12-06")])],
        index=list(root).index(at(root, "cbc:LineCountNumeric")) + 1)
    return seal(root)


def findings(root, settings=SETTINGS):
    parsed, parsed_root, _ = ubl.parse(etree.tostring(root))
    return support.check(parsed, parsed_root, settings)


def codes(root, settings=SETTINGS):
    return [f.code for f in findings(root, settings)]


# ------------------------------------------------------------------------------------------------ los XML de Odoo tal cual
def test_odoo_support_document_against_the_annex():
    """Defectos confirmados del generador de Odoo (cx_core/ubl_invoice.py): se actualiza cuando se regeneren los fixtures."""
    root = etree.fromstring((FIXTURES / f"{DS}.xml").read_bytes())
    assert sorted((f.code, f.severity) for f in findings(root, {})) == [
        ("DSAJ08a", "error"),       # PhysicalLocation/Address sin PostalZone ni CountrySubentity (CustomizationID 10)
        ("DSAJ25a", "error"),       # CompanyID del vendedor con schemeName «13» (cédula): el residente va con NIT «31» y su DV
        ("DSAZ14", "warning")]      # UNSPSC con schemeAgencyID 113: la tabla 16.3.5 y el ejemplo oficial usan 10


def test_odoo_support_adjustment_against_the_annex():
    root = etree.fromstring((FIXTURES / f"{NAS}.xml").read_bytes())
    assert sorted((f.code, f.severity) for f in findings(root, {})) == [
        ("NSAD03", "error"),        # ProfileID sin el espacio final del literal oficial (campo NSAD03 y ejemplo NotaDeAjuste.xml)
        ("NSAJ08a", "error"),
        ("NSAJ25a", "error")]


# ------------------------------------------------------------------------------------------------ documentos de oro
@pytest.mark.parametrize("name", [DS, NAS])
@pytest.mark.parametrize("build", [corrected, rich])
def test_corrected_documents_have_no_findings(name, build):
    assert codes(build(name)) == []


def test_other_documents_are_not_validated():
    parsed, root, _ = ubl.parse((FIXTURES / "invoice.xml").read_bytes())
    assert support.check(parsed, root, SETTINGS) == []
    assert support.check(None, None, SETTINGS) == []


def test_messages_and_effects_are_the_official_ones():
    root = rich(DS)
    attr(root, SNO + "/cac:PartyTaxScheme/cbc:CompanyID", "schemeName", "13")
    [found] = [f for f in findings(root) if f.code == "DSAJ25a"]
    assert (found.severity, found.message) == ("error", "El contenido de este atributo no corresponde a ’31’")
    root = rich(DS)
    attr(root, DIAN + "/*[local-name()='SoftwareSecurityCode']", "schemeAgencyID", "196")
    [found] = [f for f in findings(root) if f.code == "DSAB28"]
    assert (found.severity, found.message) == ("warning", "No informado el literal “195”")      # notificación (N), no rechazo


def test_without_the_pin_the_hashes_are_not_checked():
    root = rich(DS)
    put(root, "cbc:UUID", "0" * 96)
    assert "DSAD06" in codes(root) and "DSAD06" not in codes(root, {})


# ------------------------------------------------------------------------------------------------ una prueba por regla aplicada
def _suffix(rid):
    return "AJ08b" if rid == "DASJ08b" else (rid if rid in ("CDG01", "VLR01") else rid[2:])


def _remove(d, rid):
    parents, step = d.split(rid)
    if step.startswith("@"):
        del parents[0].attrib[step[1:]]
    else:
        parents[0].remove(parents[0].xpath(step, namespaces=NS)[0])


def _set(d, rid, value):
    parents, step = d.split(rid)
    if step.startswith("@"):
        parents[0].set(step[1:], value)
    else:
        parents[0].xpath(step, namespaces=NS)[0].text = value


def _wrong_dv(root, rel):
    return str((int(nit_check_digit(at(root, rel).text)) + 1) % 10)


# regla (sin DS/NS) -> cómo romper el documento de oro; ``L`` es la línea del documento (InvoiceLine o CreditNoteLine)
HAND = {
    "AA02": lambda r, L: drop(r, "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature"),
    "AB03": lambda r, L: dup(r, "ext:UBLExtensions/ext:UBLExtension", 0),
    "AC03": lambda r, L: dup(r, "ext:UBLExtensions/ext:UBLExtension", 1),
    "AB05a": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='InvoiceAuthorization']", "18764-X"),
    "AB07a": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizationPeriod']/cbc:StartDate", "2999-01-01"),
    "AD09a": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizationPeriod']/cbc:StartDate", "2999-01-01"),
    "AB08a": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizationPeriod']/cbc:EndDate", "2000-01-01"),
    "AD09b": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizationPeriod']/cbc:EndDate", "2000-01-01"),
    "AB10": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizedInvoices']/*[local-name()='Prefix']", "ZZ"),
    "AD05a": lambda r, L: put(r, "cbc:ID", "SEDS 986595989"),
    "AD05b": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizedInvoices']/*[local-name()='From']", "999999999"),
    "AD05c": lambda r, L: put(r, INVOICE_CONTROL + "/*[local-name()='AuthorizedInvoices']/*[local-name()='To']", "1"),
    "AB22b": lambda r, L: attr(r, DIAN + "/*[local-name()='SoftwareProvider']/*[local-name()='ProviderID']", "schemeID",
                               _wrong_dv(r, DIAN + "/*[local-name()='SoftwareProvider']/*[local-name()='ProviderID']")),
    "AB24b": lambda r, L: put(r, DIAN + "/*[local-name()='SoftwareProvider']/*[local-name()='SoftwareID']", "00000000-0000-4000-8000-000000000000"),
    "AB27b": lambda r, L: put(r, DIAN + "/*[local-name()='SoftwareSecurityCode']", "0" * 96),
    "AB36": lambda r, L: put(r, DIAN + "/*[local-name()='QRCode']", "NumDS: X"),
    "AD06": lambda r, L: put(r, "cbc:UUID", "0" * 96),
    "AD10": lambda r, L: put(r, "cbc:IssueTime", "15:29:49Z"),
    "AD15b": lambda r, L: attr(r, "cac:LegalMonetaryTotal/cbc:PayableAmount", "currencyID", "USD"),
    "AD16": lambda r, L: put(r, "cbc:LineCountNumeric", "9"),
    "AR01": lambda r, L: (drop(r, "cac:PaymentExchangeRate"), put(r, "cbc:DocumentCurrencyCode", "USD")),
    "AJ08a": lambda r, L: drop(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:PostalZone"),
    "AJ08b": lambda r, L: (put(r, "cbc:CustomizationID", "11"), drop(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:CityName")),
    "AJ10b": lambda r, L: (put(r, "cbc:CustomizationID", "11"), drop(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:CityName")),
    "AJ09": lambda r, L: put(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:ID", "99999"),
    "AJ12": lambda r, L: put(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:CountrySubentityCode", "00"),
    "AJ73": lambda r, L: put(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:PostalZone", "ZZZZZZ"),
    "AJ16a": lambda r, L: put(r, SNO + "/cac:PhysicalLocation/cac:Address/cac:Country/cbc:IdentificationCode", "US"),
    "AJ16b": lambda r, L: (put(r, "cbc:CustomizationID", "11"), put(r, SNO + "/cac:PhysicalLocation/cac:Address/cac:Country/cbc:IdentificationCode", "ZZ")),
    "AJ17a": lambda r, L: put(r, SNO + "/cac:PhysicalLocation/cac:Address/cac:Country/cbc:Name", "Atlantis"),
    "AJ18": lambda r, L: attr(r, SNO + "/cac:PhysicalLocation/cac:Address/cac:Country/cbc:Name", "languageID", "en"),
    "AJ18a": lambda r, L: attr(r, SNO + "/cac:PhysicalLocation/cac:Address/cac:Country/cbc:Name", "languageID", "en"),
    "AJ18b": lambda r, L: (put(r, "cbc:CustomizationID", "11"), attr(r, SNO + "/cac:PhysicalLocation/cac:Address/cac:Country/cbc:Name", "languageID", "zz")),
    "AJ24a": lambda r, L: at(r, SNO + "/cac:PartyTaxScheme/cbc:CompanyID").attrib.pop("schemeID"),
    "AJ24b": lambda r, L: attr(r, SNO + "/cac:PartyTaxScheme/cbc:CompanyID", "schemeID", _wrong_dv(r, SNO + "/cac:PartyTaxScheme/cbc:CompanyID")),
    "AJ25a": lambda r, L: attr(r, SNO + "/cac:PartyTaxScheme/cbc:CompanyID", "schemeName", "13"),
    "AJ25b": lambda r, L: (put(r, "cbc:CustomizationID", "11"), attr(r, SNO + "/cac:PartyTaxScheme/cbc:CompanyID", "schemeName", "99")),
    "AJ26": lambda r, L: put(r, SNO + "/cac:PartyTaxScheme/cbc:TaxLevelCode", "R-99-PN;X-00"),
    "AK24a": lambda r, L: at(r, ABS + "/cac:PartyTaxScheme/cbc:CompanyID").attrib.pop("schemeID"),
    "AK24b": lambda r, L: attr(r, ABS + "/cac:PartyTaxScheme/cbc:CompanyID", "schemeID", _wrong_dv(r, ABS + "/cac:PartyTaxScheme/cbc:CompanyID")),
    "AK26": lambda r, L: put(r, ABS + "/cac:PartyTaxScheme/cbc:TaxLevelCode", "X-00"),
    "AN03b": lambda r, L: drop(r, "cac:PaymentMeans/cbc:PaymentMeansCode"),
    "AN04": lambda r, L: put(r, "cac:PaymentMeans/cbc:ID", "2"),
    "AQ02": lambda r, L: put(r, "cac:AllowanceCharge/cbc:ID", "7", 1),
    "AQ03": lambda r, L: put(r, "cac:AllowanceCharge/cbc:ChargeIndicator", "quizás"),
    "AQ04": lambda r, L: drop(r, "cac:AllowanceCharge/cbc:AllowanceChargeReasonCode"),
    "AQ06": lambda r, L: put(r, "cac:AllowanceCharge/cbc:MultiplierFactorNumeric", "150.00"),
    "AQ07": lambda r, L: put(r, "cac:AllowanceCharge/cbc:Amount", "9999.00"),
    "AS01a": lambda r, L: dup(r, "cac:TaxTotal"),
    "AS02": lambda r, L: put(r, "cac:TaxTotal/cbc:TaxAmount", "1.00"),
    "AS07": lambda r, L: put(r, "cac:TaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "1.00"),
    "AS14": lambda r, L: put(r, "cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", "7.00"),
    "AT02": lambda r, L: put(r, "cac:WithholdingTaxTotal/cbc:TaxAmount", "1.00"),
    "AT07": lambda r, L: put(r, "cac:WithholdingTaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "1.00"),
    "AT10": lambda r, L: put(r, "cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", "9.99"),
    "AU02": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:LineExtensionAmount", "1.00"),
    "AU04": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", "1.00"),
    "AU06": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount", "1.00"),
    "AU08": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:AllowanceTotalAmount", "1.00"),
    "AU10": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:ChargeTotalAmount", "1.00"),
    "AU14": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:PayableAmount", "1.00"),
    "AV01": lambda r, L: [r.remove(n) for n in r.xpath(L, namespaces=NS)],
    "AV02a": lambda r, L: put(r, L + "/cbc:ID", "1", 1),
    "AV02b": lambda r, L: put(r, L + "/cbc:ID", "5", 1),
    "AV04b": lambda r, L: put(r, L + "/*[local-name()='InvoicedQuantity' or local-name()='CreditedQuantity']", "-1.000000"),
    "AV06": lambda r, L: put(r, L + "/cbc:LineExtensionAmount", "1.00"),
    "AX01": lambda r, L: dup(r, L + "/cac:TaxTotal"),
    "AX02": lambda r, L: put(r, L + "/cac:TaxTotal/cbc:TaxAmount", "1.00"),
    "AX07": lambda r, L: put(r, L + "/cac:TaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "1.00"),
    "AX14": lambda r, L: put(r, L + "/cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", "7.00"),
    "AY01": lambda r, L: dup(r, L + "/cac:WithholdingTaxTotal"),
    "AY02": lambda r, L: put(r, L + "/cac:WithholdingTaxTotal/cbc:TaxAmount", "1.00"),
    "AY05": lambda r, L: put(r, L + "/cac:WithholdingTaxTotal/cac:TaxSubtotal/cbc:TaxableAmount", "1.00"),
    "AY07": lambda r, L: put(r, L + "/cac:WithholdingTaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "1.00"),
    "AY10": lambda r, L: put(r, L + "/cac:WithholdingTaxTotal/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", "9.99"),
    "AZ14": lambda r, L: attr(r, L + "/cac:Item/cac:StandardItemIdentification/cbc:ID", "schemeAgencyID", "113"),
    "BE02": lambda r, L: put(r, L + "/cac:AllowanceCharge/cbc:ID", "9"),
    "BE03": lambda r, L: put(r, L + "/cac:AllowanceCharge/cbc:ChargeIndicator", "quizás"),
    "BE05": lambda r, L: put(r, L + "/cac:AllowanceCharge/cbc:MultiplierFactorNumeric", "150.00"),
    "BE06": lambda r, L: put(r, L + "/cac:AllowanceCharge/cbc:Amount", "9999.00"),
    "BG06": lambda r, L: put(r, "cac:BillingReference/cac:InvoiceDocumentReference/cbc:IssueDate", "2999-01-01"),
    "BH06": lambda r, L: put(r, "cac:BillingReference/cac:CreditNoteDocumentReference/cbc:IssueDate", "2999-01-01"),
    "FC02b": lambda r, L: put(r, L + "/cac:InvoicePeriod/cbc:StartDate", "2020-01-01"),
    "CDG01": lambda r, L: put(r, SNO + "/cac:PhysicalLocation/cac:Address/cbc:ID", "05001"),
    "VLR01": lambda r, L: put(r, "cac:LegalMonetaryTotal/cbc:PayableAmount", "-5.00"),
}
CASES = [(doc, rid) for doc in ("DS", "NAS") for rid in support.applied(doc)]


def _break(name, rid):
    """El documento de oro ya roto para ``rid``, listo para ``check``."""
    root = rich(name)
    parsed, parsed_root, _ = ubl.parse(etree.tostring(root))
    d = support._Doc(parsed, parsed_root, SETTINGS)
    suffix = _suffix(rid)
    if suffix in HAND:
        HAND[suffix](parsed_root, line_tag(name))
    elif suffix in support.PRES:
        _remove(d, rid)
    elif suffix in support.LIT:
        _set(d, rid, "ZZZ")
    elif suffix in support.NAME:
        _set(d, rid, "Nombre erróneo")
    elif suffix in support.EQ:
        _set(d, rid, "9.99")
    else:
        _set(d, rid, "ZZ9")                                                  # fuera de la lista del numeral 16
    return parsed_root


@pytest.mark.parametrize("doc,rid", CASES, ids=[f"{d}-{r}" for d, r in CASES])
def test_each_rule_fails_with_its_mutation_and_passes_without_it(doc, rid):
    name = DS if doc == "DS" else NAS
    assert rid not in codes(rich(name))
    assert rid in codes(_break(name, rid))


def test_every_hand_mutation_is_for_an_applied_rule():
    applied = {_suffix(rid) for doc in ("DS", "NAS") for rid in support.applied(doc)}
    assert set(HAND) <= applied


def test_ds_and_nas_get_their_own_rules():
    ds, nas = set(support.applied("DS")), set(support.applied("NAS"))
    assert {"DSAB05a", "DSFC01", "DSAT02", "DSBH03"} <= ds and not {"DSAB05a", "DSFC01", "DSAT02"} & nas
    assert {"NSBF01", "NSBG04", "NSAJ18"} <= nas and not {"NSBF01", "NSBG04"} & ds
    assert "NSBF01" in codes(_break(NAS, "NSBF01"))


def test_every_rule_of_the_annex_is_applied_or_explained():
    explained = {s for ids in support.NOT_IMPLEMENTED.values() for s in ids.split()}
    for doc in ("DS", "NAS"):
        applied = set(support.applied(doc))
        for rid, rule in support.rules().items():
            if rule["doc"] != doc or rid in applied or rid.startswith("DC"):
                continue
            covered_by_currency = rule["message"].startswith("Remítase a regla") and "15b" in rule["message"]
            assert covered_by_currency or _suffix(rid) in explained or rid in explained, rid


def test_data_come_from_the_annex_v1_1():
    meta = support._data()[3]
    assert meta["version"] == "1.1" and "000167" in meta["resolucion"]
    assert len(support.fields()) == 489 and len(support.rules()) == 509
    assert re.fullmatch(r"[A-Z]{2,4}\d{2,3}[a-z]{0,2}", "DSAJ25a") and support.rules()["DSAJ25a"]["effect"] == "R"
