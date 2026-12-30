"""Reglas de contenido de factura, nota crédito y nota débito (sandbox/official/invoice.py).

Cada regla implementada tiene un caso en ``CASES`` que la dispara alterando un elemento de un documento sano. El documento sano es la
fixture de Odoo con el único defecto que el módulo encuentra en ella corregido (falta ``cbc:CountrySubentity``): así un caso que no
dispara su regla, o una regla que dispara de más sobre el documento sano, rompe la prueba.
"""
import copy
import hashlib
import re
from pathlib import Path

import pytest
from lxml import etree

from sandbox import ubl
from sandbox.official import invoice, lists, rules

FIX = Path(__file__).parent / "fixtures" / "odoo"
KINDS = {"F": "invoice", "C": "credit_note", "D": "debit_note"}
NSX = {"cac": ubl.NS["cac"], "cbc": ubl.NS["cbc"], "ext": ubl.NS["ext"], "sts": ubl.NS["sts"], "ds": ubl.NS["ds"]}
NSDECL = " ".join(f'xmlns:{k}="{v}"' for k, v in NSX.items())


def load(kind: str):
    return etree.fromstring((FIX / f"{kind}.xml").read_bytes())


def healthy(kind: str):
    """La fixture de Odoo con el nombre del departamento que el generador omite cuando el tercero no tiene ``state_id``."""
    root = load(kind)
    for code in root.xpath("//cbc:CountrySubentityCode", namespaces=NSX):
        if code.getparent().find("cbc:CountrySubentity", NSX) is None and code.getparent().find("cbc:ID", NSX) is not None:
            el = etree.Element("{%s}CountrySubentity" % NSX["cbc"])
            el.text = "Bolívar" if code.text == "13" else "Bogotá D.C."
            code.addprevious(el)
    return root


def run(root, settings=None):
    parsed, root2, _ = ubl.parse(etree.tostring(root))
    return invoice.check(parsed, root2, settings or {})


def mutate(root, ops, kind):
    c = invoice.Ctx(root, None, {})
    for op, path, *rest in ops:
        value = rest[0] if rest else None
        if isinstance(value, dict):
            value = value.get(kind)
        for node in c.xp(path):
            if op == "dup":
                node.addnext(copy.deepcopy(node))
            elif op == "add":
                node.append(etree.fromstring(f"<w {NSDECL}>{value}</w>")[0])
            elif op == "del" and isinstance(node, str):
                del node.getparent().attrib[node.attrname]
            elif op == "del":
                node.getparent().remove(node)
            elif isinstance(node, str):                                    # atributo
                node.getparent().set(node.attrname, value)
            else:
                node.text = value
    return root


S, C_, L = "{S}", "{C}", "{L}"
SADDR = S + "/cac:PhysicalLocation/cac:Address"
SREG = S + "/cac:PartyTaxScheme/cac:RegistrationAddress"
CADDR = C_ + "/cac:PhysicalLocation/cac:Address"
CREG = C_ + "/cac:PartyTaxScheme/cac:RegistrationAddress"
SCHEME_ID = S + "/cac:PartyTaxScheme/cbc:CompanyID"
LEGAL_ID = S + "/cac:PartyLegalEntity/cbc:CompanyID"
CSCHEME_ID = C_ + "/cac:PartyTaxScheme/cbc:CompanyID"
CLEGAL_ID = C_ + "/cac:PartyLegalEntity/cbc:CompanyID"
DIAN = "{X}"
SW = DIAN + "/sts:SoftwareProvider/sts:SoftwareID"
AUTH = DIAN + "/sts:AuthorizationProvider/sts:AuthorizationProviderID"
SRC = DIAN + "/sts:InvoiceSource/cbc:IdentificationCode"
HEAD_TAX = "cac:TaxTotal"
LINE_TAX = L + "/cac:TaxTotal"
SIGTIME = "ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature/ds:Object/xades:QualifyingProperties/" \
          "xades:SignedProperties/xades:SignedSignatureProperties/xades:SigningTime"
ALLOW = lambda *inner: "<cac:AllowanceCharge>" + "".join(inner) + "</cac:AllowanceCharge>"           # noqa: E731
CHARGE_FALSE = "<cbc:ChargeIndicator>false</cbc:ChargeIndicator>"
RATE = ("<cac:PaymentExchangeRate><cbc:SourceCurrencyCode>USD</cbc:SourceCurrencyCode><cbc:SourceCurrencyBaseRate>2.00"
        "</cbc:SourceCurrencyBaseRate><cbc:TargetCurrencyCode>EUR</cbc:TargetCurrencyCode><cbc:TargetCurrencyBaseRate>3.00"
        "</cbc:TargetCurrencyBaseRate><cbc:CalculationRate>0</cbc:CalculationRate></cac:PaymentExchangeRate>")
WITHHOLD = ('<cac:WithholdingTaxTotal><cbc:TaxAmount currencyID="COP">999.00</cbc:TaxAmount><cac:TaxSubtotal><cbc:TaxableAmount '
            'currencyID="COP">1000.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="COP">1.00</cbc:TaxAmount><cac:TaxCategory>'
            '<cbc:Percent>2.50</cbc:Percent><cac:TaxScheme><cbc:ID>06</cbc:ID><cbc:Name>ReteFuente</cbc:Name></cac:TaxScheme>'
            '</cac:TaxCategory></cac:TaxSubtotal></cac:WithholdingTaxTotal>')
PREPAID = ('<cac:PrepaidPayment><cbc:ID/><cbc:PaidAmount currencyID="COP">999999.00</cbc:PaidAmount></cac:PrepaidPayment>')
DOC_REF = "cac:BillingReference/cac:InvoiceDocumentReference"


def case(bases, *ops, kinds="FCD", settings=None):
    return (tuple(bases.split()), ops, kinds, settings)


CASES = [
    # ---- cabecera
    case("AD01", ("set", "cbc:UBLVersionID", "UBL 2.0")),
    case("AD03", ("set", "cbc:ProfileID", "otro")),
    case("AD04", ("set", "cbc:ProfileExecutionID", "3")),
    case("AD05a", ("set", "cbc:ID", "SETP-1")),
    case("AD05b", ("set", "cbc:ID", "SETP1"), kinds="F"),
    case("AD05c", ("set", "cbc:ID", "SETP999999999"), kinds="F"),
    case("AD05d", ("set", "cbc:ID", "XXXX990000001"), kinds="F"),
    case("AD07", ("set", "cbc:UUID/@schemeID", "3")),
    case("AD08", ("set", "cbc:UUID/@schemeName", "CUFE-SHA1")),
    case("AD09a AB07a", ("set", "{X}/sts:InvoiceControl/sts:AuthorizationPeriod/cbc:StartDate", "2030-01-01"), kinds="F"),
    case("AD09b AB08a", ("set", "{X}/sts:InvoiceControl/sts:AuthorizationPeriod/cbc:EndDate", "2020-01-01"), kinds="F"),
    case("AD09e", ("set", SIGTIME, "2020-01-01T10:00:00-05:00")),
    case("AD10", ("set", "cbc:IssueTime", "15:29:47Z")),
    case("AD12a", ("set", "{TC}", "99"), kinds="F"),
    case("AD15a", ("set", "cbc:DocumentCurrencyCode", "cop")),
    case("AD15b", ("set", "{T}/cbc:PayableAmount/@currencyID", "USD")),
    case("AD16", ("set", "cbc:LineCountNumeric", "3")),
    case("AA02", ("del", "ext:UBLExtensions/ext:UBLExtension[ext:ExtensionContent/ds:Signature]")),
    case("AB03", ("dup", "ext:UBLExtensions/ext:UBLExtension[ext:ExtensionContent/sts:DianExtensions]")),
    case("AC03", ("dup", "ext:UBLExtensions/ext:UBLExtension[ext:ExtensionContent/ds:Signature]")),
    case("AB05a", ("set", DIAN + "/sts:InvoiceControl/sts:InvoiceAuthorization", ""), kinds="F"),
    case("AB10a", ("set", DIAN + "/sts:InvoiceControl/sts:AuthorizedInvoices/sts:Prefix", "ZZZZ"), kinds="F"),
    case("AB11a", ("del", DIAN + "/sts:InvoiceControl/sts:AuthorizedInvoices/sts:From"), kinds="F"),
    case("AB12a", ("del", DIAN + "/sts:InvoiceControl/sts:AuthorizedInvoices/sts:To"), kinds="F"),
    case("AB14", ("set", SRC, "XX")),
    case("AB15", ("set", SRC + "/@listAgencyID", "7")),
    case("AB16", ("set", SRC + "/@listAgencyName", "otra")),
    case("AB17", ("set", SRC + "/@listSchemeURI", "urn:otro")),
    case("AB19a", ("set", DIAN + "/sts:SoftwareProvider/sts:ProviderID", "")),
    case("AB22a", ("del", DIAN + "/sts:SoftwareProvider/sts:ProviderID/@schemeID")),
    case("AB22b", ("set", DIAN + "/sts:SoftwareProvider/sts:ProviderID/@schemeID", "9")),
    case("AB24a", ("set", SW, "")),
    case("AB25", ("set", SW + "/@schemeAgencyID", "1")),
    case("AB26", ("set", SW + "/@schemeAgencyName", "x")),
    case("AB27a", ("set", DIAN + "/sts:SoftwareSecurityCode", "")),
    case("AB27b", settings={"software_pin": "1234"}),
    case("AB28", ("set", DIAN + "/sts:SoftwareSecurityCode/@schemeAgencyID", "1")),
    case("AB29", ("set", DIAN + "/sts:SoftwareSecurityCode/@schemeAgencyName", "x")),
    case("AB31", ("set", AUTH, "123")),
    case("AB32", ("set", AUTH + "/@schemeAgencyID", "1")),
    case("AB33", ("set", AUTH + "/@schemeAgencyName", "x")),
    case("AB34", ("del", AUTH + "/@schemeID")),
    case("AB35", ("set", AUTH + "/@schemeName", "13")),
    case("AB36", ("set", DIAN + "/sts:QRCode", "")),
    case("CDG01", ("set", SADDR + "/cbc:CountrySubentityCode", "05")),
    case("VLR01", ("set", L + "/cac:Price/cbc:PriceAmount", "-5.00")),
    # ---- emisor
    case("AJ01", ("del", "cac:AccountingSupplierParty")),
    case("AJ02a", ("del", "cac:AccountingSupplierParty/cbc:AdditionalAccountID")),
    case("AJ03", ("del", S)),
    case("AJ08", ("del", SADDR + "/cbc:CityName")),
    case("AJ28", ("del", SREG + "/cbc:CityName")),
    case("AJ15", ("del", SADDR + "/cac:Country")),
    case("AJ16", ("set", SADDR + "/cac:Country/cbc:IdentificationCode", "US")),
    case("AJ17", ("set", SADDR + "/cac:Country/cbc:Name", "Colombiaa")),
    case("AJ18", ("set", SADDR + "/cac:Country/cbc:Name/@languageID", "en")),
    case("AJ35", ("del", SREG + "/cac:Country")),
    case("AJ36", ("set", SREG + "/cac:Country/cbc:IdentificationCode", "US")),
    case("AJ37", ("set", SREG + "/cac:Country/cbc:Name", "Colombiaa")),
    case("AJ38", ("set", SREG + "/cac:Country/cbc:Name/@languageID", "en")),
    case("AJ19", ("del", S + "/cac:PartyTaxScheme")),
    case("AJ20", ("set", S + "/cac:PartyTaxScheme/cbc:RegistrationName", "")),
    case("AJ22", ("set", SCHEME_ID + "/@schemeAgencyID", "1")),
    case("AJ23", ("set", SCHEME_ID + "/@schemeAgencyName", "x")),
    case("AJ24a", ("del", SCHEME_ID + "/@schemeID")),
    case("AJ24b", ("set", SCHEME_ID + "/@schemeID", "9")),
    case("AJ25", ("set", SCHEME_ID + "/@schemeName", "13")),
    case("AJ39", ("del", S + "/cac:PartyTaxScheme/cac:TaxScheme")),
    case("AJ42", ("del", S + "/cac:PartyLegalEntity")),
    case("AJ43a", ("set", S + "/cac:PartyLegalEntity/cbc:RegistrationName", "")),
    case("AJ45", ("set", LEGAL_ID + "/@schemeAgencyID", "1")),
    case("AJ46", ("set", LEGAL_ID + "/@schemeAgencyName", "x")),
    case("AJ47", ("del", LEGAL_ID + "/@schemeID")),
    case("AJ48", ("set", LEGAL_ID + "/@schemeName", "13")),
    # ---- adquirente
    case("AK01", ("del", "cac:AccountingCustomerParty")),
    case("AK02", ("del", "cac:AccountingCustomerParty/cbc:AdditionalAccountID")),
    case("AK03", ("del", C_)),
    case("AK08", ("del", CADDR + "/cbc:CityName")),
    case("AK28", ("del", CREG)),
    case("AK15", ("del", CADDR + "/cac:Country")),
    case("AK18", ("set", CADDR + "/cac:Country/cbc:Name/@languageID", "en")),
    case("AK35", ("del", CREG + "/cac:Country")),
    case("AK38", ("set", CREG + "/cac:Country/cbc:Name/@languageID", "en")),
    case("AK20", ("set", C_ + "/cac:PartyTaxScheme/cbc:RegistrationName", "")),
    case("AK21", ("set", CSCHEME_ID, "")),
    case("AK22", ("set", CSCHEME_ID + "/@schemeAgencyID", "1")),
    case("AK23", ("set", CSCHEME_ID + "/@schemeAgencyName", "x")),
    case("AK24", ("del", CSCHEME_ID + "/@schemeID")),
    case("AK25", ("set", CSCHEME_ID + "/@schemeID", "9")),
    case("AK39", ("del", C_ + "/cac:PartyTaxScheme/cac:TaxScheme")),
    case("AK42", ("del", C_ + "/cac:PartyLegalEntity")),
    case("AK43", ("set", C_ + "/cac:PartyLegalEntity/cbc:RegistrationName", "")),
    case("AK44", ("set", CLEGAL_ID, "")),
    case("AK45", ("set", CLEGAL_ID + "/@schemeAgencyID", "1")),
    case("AK46", ("set", CLEGAL_ID + "/@schemeAgencyName", "x")),
    case("AK47", ("del", CLEGAL_ID + "/@schemeID")),
    case("AK61", ("set", "cac:AccountingCustomerParty/cbc:AdditionalAccountID", "2")),
    case("AK62", ("set", "cac:AccountingCustomerParty/cbc:AdditionalAccountID", "2"),
         ("add", C_, "<cac:PartyIdentification><cbc:ID/></cac:PartyIdentification>")),
    # ---- pago, descuentos, tasa, anticipos
    case("AN01", ("del", "cac:PaymentMeans")),
    case("AN04", ("set", "cac:PaymentMeans/cbc:ID", "2")),
    case("BD02@F BD05@F BD03@F", ("add", ".", PREPAID), kinds="F"),
    case("AQ03", ("add", ".", ALLOW("<cbc:ChargeIndicator>quizá</cbc:ChargeIndicator>"))),
    case("AQ04 AQ05", ("add", ".", ALLOW(CHARGE_FALSE, '<cbc:Amount currencyID="COP">1.00</cbc:Amount>'))),
    case("AQ06", ("add", ".", ALLOW(CHARGE_FALSE, "<cbc:MultiplierFactorNumeric>150</cbc:MultiplierFactorNumeric>"))),
    case("AQ07", ("add", ".", ALLOW(CHARGE_FALSE, '<cbc:Amount currencyID="COP">500.00</cbc:Amount>',
                                   '<cbc:BaseAmount currencyID="COP">100.00</cbc:BaseAmount>'))),
    case("BE03", ("add", L, ALLOW("<cbc:ChargeIndicator>quizá</cbc:ChargeIndicator>"))),
    case("BE05", ("add", L, ALLOW(CHARGE_FALSE, "<cbc:MultiplierFactorNumeric>150</cbc:MultiplierFactorNumeric>"))),
    case("BE06", ("add", L, ALLOW(CHARGE_FALSE, '<cbc:Amount currencyID="COP">500.00</cbc:Amount>',
                                  '<cbc:BaseAmount currencyID="COP">100.00</cbc:BaseAmount>'))),
    case("AR01", ("set", "cbc:DocumentCurrencyCode", "USD")),
    case("AR02 AR03 AR04 AR05 AR06 AR07", ("add", ".", RATE)),
    # ---- impuestos
    case("AS01a", ("dup", HEAD_TAX)),
    case("AS01b", ("set", HEAD_TAX + "/cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme/cbc:ID", "04")),
    case("AT01", ("dup", "cac:WithholdingTaxTotal"), kinds="F"),
    case("AX01", ("dup", LINE_TAX)),
    case("AS02", ("set", HEAD_TAX + "/cbc:TaxAmount", "25000.00")),
    case("AS07", ("set", HEAD_TAX + "/cac:TaxSubtotal/cbc:TaxAmount", "25000.00")),
    case("AT02", ("set", "cac:WithholdingTaxTotal/cbc:TaxAmount", "9999.00"), kinds="F"),
    case("AT07", ("set", "cac:WithholdingTaxTotal/cac:TaxSubtotal/cbc:TaxAmount", "9999.00"), kinds="F"),
    case("AX02", ("set", LINE_TAX + "/cbc:TaxAmount", "25000.00")),
    case("AX07", ("set", LINE_TAX + "/cac:TaxSubtotal/cbc:TaxAmount", "25000.00")),
    case("AY02 AY07", ("add", L, WITHHOLD)),
    case("AS04", ("del", HEAD_TAX + "/cac:TaxSubtotal")),
    case("AS05", ("del", HEAD_TAX + "/cac:TaxSubtotal/cbc:TaxableAmount")),
    case("AS13", ("del", HEAD_TAX + "/cac:TaxSubtotal/cac:TaxCategory")),
    case("AS15", ("del", HEAD_TAX + "/cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme")),
    case("AX05", ("del", LINE_TAX + "/cac:TaxSubtotal/cbc:TaxableAmount")),
    case("AX13", ("del", LINE_TAX + "/cac:TaxSubtotal/cac:TaxCategory")),
    case("AX15", ("del", LINE_TAX + "/cac:TaxSubtotal/cac:TaxCategory/cac:TaxScheme")),
    case("AT05 AT11", ("add", ".", '<cac:WithholdingTaxTotal><cbc:TaxAmount currencyID="COP">0.00</cbc:TaxAmount><cac:TaxSubtotal><cbc:TaxAmount '
                       'currencyID="COP">0.00</cbc:TaxAmount><cac:TaxCategory/></cac:TaxSubtotal></cac:WithholdingTaxTotal>'), kinds="F"),
    case("AY04", ("add", L, '<cac:WithholdingTaxTotal><cbc:TaxAmount currencyID="COP">0.00</cbc:TaxAmount></cac:WithholdingTaxTotal>')),
    case("AY05 AY09", ("add", L, '<cac:WithholdingTaxTotal><cbc:TaxAmount currencyID="COP">0.00</cbc:TaxAmount><cac:TaxSubtotal><cbc:TaxAmount '
                       'currencyID="COP">0.00</cbc:TaxAmount></cac:TaxSubtotal></cac:WithholdingTaxTotal>')),
    case("AY11", ("add", L, '<cac:WithholdingTaxTotal><cbc:TaxAmount currencyID="COP">0.00</cbc:TaxAmount><cac:TaxSubtotal><cbc:TaxableAmount '
                  'currencyID="COP">1.00</cbc:TaxableAmount><cbc:TaxAmount currencyID="COP">0.00</cbc:TaxAmount><cac:TaxCategory/>'
                  '</cac:TaxSubtotal></cac:WithholdingTaxTotal>')),
    # ---- documentos referenciados y entrega
    case("AI01", ("set", "{TC}", "03"), kinds="F"),
    case("AI02 AI03", ("add", ".", "<cac:AdditionalDocumentReference/>")),
    case("AI04", ("add", ".", '<cac:AdditionalDocumentReference><cbc:ID>A1</cbc:ID><cbc:UUID schemeName="MD5">abc</cbc:UUID>'
                  '</cac:AdditionalDocumentReference>')),
    case("AI05", ("set", "{TC}", "03"), ("add", ".", "<cac:AdditionalDocumentReference><cbc:ID>A1</cbc:ID><cbc:UUID>abc</cbc:UUID>"
                                                      "</cac:AdditionalDocumentReference>"), kinds="F"),
    case("AM09", ("add", ".", "<cac:Delivery><cac:DeliveryAddress/></cac:Delivery>")),
    case("AM10 AM11", ("add", ".", "<cac:Delivery><cac:DeliveryAddress><cac:AddressLine/></cac:DeliveryAddress></cac:Delivery>")),
    # ---- totales
    case("AU01", ("del", "{T}")),
    case("AU02", ("set", "{T}/cbc:LineExtensionAmount", "5.00")),
    case("AU04", ("set", "{T}/cbc:TaxExclusiveAmount", "5.00")),
    case("AU06", ("set", "{T}/cbc:TaxInclusiveAmount", "5.00")),
    case("AU08", ("add", "{T}", '<cbc:AllowanceTotalAmount currencyID="COP">50.00</cbc:AllowanceTotalAmount>')),
    case("AU10", ("add", "{T}", '<cbc:ChargeTotalAmount currencyID="COP">50.00</cbc:ChargeTotalAmount>')),
    case("AU12", ("add", "{T}", '<cbc:PrepaidAmount currencyID="COP">50.00</cbc:PrepaidAmount>')),
    case("AU14", ("set", "{T}/cbc:PayableAmount", "5.00")),
    # ---- líneas
    case("AV01", ("del", L)),
    case("AV02a", ("set", L + "/cbc:ID", "")),
    case("AV02b", ("set", L + "/cbc:ID", "5")),
    case("AV04a", ("del", L + "/{Q}")),
    case("AV04b", ("set", L + "/{Q}", "-1")),
    case("AV06", ("set", L + "/cbc:LineExtensionAmount", "5.00")),
    case("AZ01", ("del", L + "/cac:Item")),
    case("AZ02", ("set", L + "/cac:Item/cbc:Description", "")),
    case("AZ09", ("del", L + "/cac:Item/cac:StandardItemIdentification")),
    case("AZ10", ("set", L + "/cac:Item/cac:StandardItemIdentification/cbc:ID", "")),
    case("AZ14@F", ("set", L + "/cac:Item/cac:StandardItemIdentification/cbc:ID/@schemeID", "010"), kinds="F"),
    case("BB01", ("del", L + "/cac:Price")),
    case("BB02", ("set", L + "/cac:Price/cbc:PriceAmount", "")),
    case("BB04", ("del", L + "/cac:Price/cbc:BaseQuantity")),
    # ---- notas (solo C y D)
    case("BF01@CD", ("del", "cac:DiscrepancyResponse"), kinds="CD"),
    case("AE02 AE03 AE04 AE05", ("add", ".", "<cac:InvoicePeriod/>")),
    case("BF02@CD", ("del", "cac:DiscrepancyResponse/cbc:ReferenceID"), kinds="CD"),
    case("BF03@CD", ("set", "cac:DiscrepancyResponse/cbc:ResponseCode", ""), kinds="CD"),
    case("BF04@CD", ("set", "cac:DiscrepancyResponse/cbc:Description", ""), kinds="CD"),
    case("BF03a@CD", ("set", "cbc:CustomizationID", {"C": "22"}), ("set", "cac:DiscrepancyResponse/cbc:ResponseCode", "2"), kinds="C"),
    case("BG01@CD", ("del", "cac:BillingReference"), kinds="CD"),
    case("BG02@CD", ("del", DOC_REF), kinds="CD"),
    case("BG03@CD", ("set", DOC_REF + "/cbc:ID", ""), kinds="CD"),
    case("BG04@CD", ("set", DOC_REF + "/cbc:UUID", ""), kinds="CD"),
    case("BG05@CD", ("set", DOC_REF + "/cbc:UUID/@schemeName", "otro"), kinds="CD"),
    case("BG06@CD", ("set", DOC_REF + "/cbc:IssueDate", "2030-01-01"), kinds="CD"),
    # ---- reglas propias de lists.py (las declarativas se recorren en test_official_lists.py)
    case("AD02", ("set", "cbc:CustomizationID", "99")),
    case("AB23", ("set", DIAN + "/sts:SoftwareProvider/sts:ProviderID/@schemeName", "13")),
    case("AW03", ("add", L, "<cac:PricingReference/>")),
    case("AJ61", ("add", S + "/cac:PartyLegalEntity", '<cac:ShareholderParty><cac:Party><cac:PartyTaxScheme><cbc:CompanyID schemeName="13">1'
                  "</cbc:CompanyID></cac:PartyTaxScheme></cac:Party></cac:ShareholderParty>")),
    case("AS09", ("add", HEAD_TAX + "/cac:TaxSubtotal/cac:TaxCategory", '<cbc:PerUnitAmount currencyID="COP">1.00</cbc:PerUnitAmount>')),
    case("AS11", ("add", HEAD_TAX + "/cac:TaxSubtotal", "<cbc:BaseUnitMeasure>1</cbc:BaseUnitMeasure>")),
    case("AS14", ("set", HEAD_TAX + "/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", "17.00")),
    case("AX14", ("set", LINE_TAX + "/cac:TaxSubtotal/cac:TaxCategory/cbc:Percent", "17.00")),
    case("AT10", ("add", ".", WITHHOLD), ("set", "cac:WithholdingTaxTotal//cbc:Percent", "17.00")),
    case("AY10", ("add", L, WITHHOLD), ("set", L + "/cac:WithholdingTaxTotal//cbc:Percent", "17.00")),
    case("AZ11", ("set", L + "/cac:Item/cac:StandardItemIdentification/cbc:ID/@schemeID", "555")),
    case("AZ12", ("set", L + "/cac:Item/cac:StandardItemIdentification/cbc:ID/@schemeID", "010")),
    case("AM26", ("add", ".", "<cac:Delivery><cac:DeliveryParty><cac:PhysicalLocation><cac:Address/></cac:PhysicalLocation>"
                  "</cac:DeliveryParty></cac:Delivery>")),
    case("AM46", ("add", ".", "<cac:Delivery><cac:DeliveryParty><cac:PartyTaxScheme><cac:RegistrationAddress/></cac:PartyTaxScheme>"
                  "</cac:DeliveryParty></cac:Delivery>")),
]


def expected_ids(bases, pre):
    return [i for b in bases for i in invoice.ids_for(b, pre)]


def test_every_implemented_base_has_a_case():
    covered = {b for bases, *_ in CASES for b in bases}
    assert set(invoice.IMPLEMENTED) - covered - {"AD06"} - set(lists.REGISTRY) == set()
    assert covered - set(invoice.IMPLEMENTED) == set()


def test_healthy_documents_have_no_findings():
    for pre, kind in KINDS.items():
        assert [f.code for f in run(healthy(kind))] == [], kind


def test_odoo_fixtures_flag_the_missing_department_name():
    """Hallazgo contra el generador de Odoo: dirección con CountrySubentityCode pero sin CountrySubentity (FAJ08/FAJ28 son rechazo)."""
    got = {kind: {f.code: f.severity for f in run(load(kind))} for kind in KINDS.values()}
    assert got["invoice"] == {"FAJ08": "error", "FAJ28": "error", "FAK08": "warning"}
    assert got["credit_note"] == {"CAJ08": "error", "CAJ28": "warning", "CAK08": "warning"}
    assert got["debit_note"] == {"DAJ08": "error", "DAJ28": "error", "DAK08": "warning"}


@pytest.mark.parametrize("bases,ops,kinds,settings", CASES, ids=lambda v: " ".join(v) if isinstance(v, tuple) and v and isinstance(v[0], str) else None)
def test_rule_fires_when_one_element_is_altered(bases, ops, kinds, settings):
    exercised = 0
    for pre in kinds:
        want = expected_ids(bases, pre)
        if not want:
            continue
        exercised += 1
        got = {f.code: f for f in run(mutate(healthy(KINDS[pre]), ops, pre), settings)}
        for rid in want:
            assert rid in got, f"{rid} no se disparó; sí: {sorted(got)}"
            f = got[rid]
            assert f.message == rules()[rid]["message"]                          # mensaje oficial, sin tocar
            assert f.severity == ("error" if rules()[rid]["effect"] == "R" else "warning")
    assert exercised, f"{bases} no existe para {kinds}"


def test_message_and_effect_come_from_rules_json():
    f = {f.code: f for f in run(mutate(healthy("invoice"), [("set", "cbc:UBLVersionID", "UBL 2.0")], "F"))}["FAD01"]
    assert f.message == "UBLVersionID : no contiene el literal “UBL 2.1”" and f.severity == "error"


def test_a_rule_that_changes_effect_between_invoice_and_note_follows_the_annex():
    """CAE02 es rechazo en la nota crédito y notificación en la factura (FAE02)."""
    f = {f.code: f.severity for f in run(mutate(healthy("credit_note"), [("add", ".", "<cac:InvoicePeriod/>")], "C"))}
    g = {f.code: f.severity for f in run(mutate(healthy("invoice"), [("add", ".", "<cac:InvoicePeriod/>")], "F"))}
    assert f["CAE02"] == "error" and g["FAE02"] == "warning"


def test_other_documents_are_ignored():
    for name in ("event", "payroll", "support_document", "attached_document"):
        parsed, root, _ = ubl.parse((FIX / f"{name}.xml").read_bytes())
        assert invoice.check(parsed, root, {}) == []


# ------------------------------------------------------------------------------------------------------------- CUFE / CUDE
def test_cufe_preimage_matches_the_annex_example():
    """Ejemplo del numeral 11.2 del anexo: SHA-384 de la composición con ValImp2 = ValImp3 = 0.00, ambiente 1."""
    p = ubl.Parsed(kind="invoice", number="323200000129", issue_date="2019-01-16", issue_time="10:53:10-05:00", line_extension="1500000.00",
                   tax_iva="285000.00", tax_inc="0.00", tax_ica="0.00", payable="1785000.00", issuer_nit="700085371",
                   customer_id="800199436", environment="1")
    key = "693ff6f2a553c3646a063436fd4dd9ded0311471"
    assert hashlib.sha384(ubl.cufe_preimage(p, key).encode()).hexdigest() == (
        "8bb918b19ba22a694f1da11c643b5e9de39adf60311cf179179e9b33381030bcd4c3c3f156c506ed5908f9276f5bd9b4")


def _signed(kind, pre, key, type_code=None):
    root = healthy(kind)
    if type_code:
        root.find("cbc:InvoiceTypeCode", NSX).text = type_code
    parsed, _, _ = ubl.parse(etree.tostring(root))
    root.find("cbc:UUID", NSX).text = hashlib.sha384(ubl.cufe_preimage(parsed, key).encode()).hexdigest()
    return root


@pytest.mark.parametrize("pre,kind,settings,type_code", [
    ("F", "invoice", {"technical_key": "clave-tecnica"}, None),
    ("C", "credit_note", {"software_pin": "12345"}, None),
    ("D", "debit_note", {"software_pin": "12345"}, None),
    ("F", "invoice", {"software_pin": "12345", "technical_key": "otra"}, "03"),     # contingencia: PIN en lugar de la clave técnica
])
def test_cufe_cude_rule(pre, kind, settings, type_code):
    key = settings.get("software_pin") if (pre != "F" or type_code == "03") else settings["technical_key"]
    root = _signed(kind, pre, key, type_code)
    assert pre + "AD06" not in {f.code for f in run(root, settings)}
    root.find("cbc:UUID", NSX).text = "0" * 96
    got = {f.code: f for f in run(root, settings)}
    assert got[pre + "AD06"].message == rules()[pre + "AD06"]["message"]
    assert pre + "AD06" not in {f.code for f in run(root, {})}                          # sin clave no se evalúa


def test_destination_environment_must_match_the_endpoint():
    root = healthy("invoice")                                            # la fixture declara schemeID 2 (habilitación)
    assert "FAD07" not in {f.code for f in run(root, {"environment": "2"})}
    assert "FAD07" in {f.code for f in run(root, {"environment": "1"})}
    assert "FAD07" not in {f.code for f in run(root, {})}


def test_software_hash_rule_with_known_pin():
    root = healthy("invoice")
    sid = root.xpath("//sts:SoftwareID", namespaces=NSX)[0].text
    root.xpath("//sts:SoftwareSecurityCode", namespaces=NSX)[0].text = ubl.software_security_code(sid, "1234", "SETP992589986")
    assert "FAB27b" not in {f.code for f in run(root, {"software_pin": "1234"})}


# ------------------------------------------------------------------------------- las reglas hermanas F/C/D hablan del mismo elemento
def _norm(xpath: str) -> str:
    """Últimos dos tramos del xpath sin prefijos de espacio de nombres ni nombre del documento. Tres erratas del anexo se tratan como iguales:
    ``DebitNoteSource``/``CreditNoteSource`` por ``InvoiceSource``, ``Dixtensions`` por ``DianExtensions`` y ``PartyLegalEntity/@x`` por ``CompanyID/@x``."""
    parts = [p.split(":")[-1].lstrip("@") for p in "".join(xpath.split()).replace("…", "").split("/") if p][-2:]
    out = "/".join(parts)
    for a, b in (("InvoiceLine", "Line"), ("CreditNoteLine", "Line"), ("DebitNoteLine", "Line"), ("InvoicedQuantity", "Qty"),
                 ("CreditedQuantity", "Qty"), ("DebitedQuantity", "Qty"), ("CreditNoteTypeCode", "TypeCode"), ("InvoiceTypeCode", "TypeCode"),
                 ("RequestedMonetaryTotal", "Total"), ("LegalMonetaryTotal", "Total"), ("DebitNoteSource", "InvoiceSource"),
                 ("CreditNoteSource", "InvoiceSource"), ("Dixtensions", "DianExtensions"), ("PartyLegalEntity/scheme", "CompanyID/scheme")):
        out = out.replace(a, b)
    return re.sub(r"^(Invoice|CreditNote|DebitNote)/", "root/", out)


def test_twin_rules_point_at_the_same_element():
    """El prefijo F/C/D se cambia por la letra del documento: comprueba que las tres reglas apuntan al mismo último elemento del xpath."""
    bad = []
    for base in set(invoice.IMPLEMENTED) - {"AJ10", "AJ31"}:       # el xpath de FAJ10/FAJ31 salió truncado del PDF
        ids = invoice.all_ids(base)
        names = {i: _norm(rules()[i]["xpath"]) for i in ids if rules()[i]["xpath"]}
        if len(set(names.values())) > 1:
            bad.append((base, names))
    assert not bad, bad
