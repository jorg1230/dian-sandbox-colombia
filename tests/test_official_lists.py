"""Reglas de las listas de la caja de herramientas y FAU04, un caso por grupo sobre la factura sana de test_official_invoice."""
import copy
import re

import pytest
from lxml import etree

from sandbox.official import invoice, lists, transport
from tests.test_official_invoice import KINDS, L, NSX, SADDR, S, healthy, mutate, run

TAXLEVEL = S + "/cac:PartyTaxScheme/cbc:TaxLevelCode"
CATEGORY = L + "/cac:TaxTotal/cac:TaxSubtotal/cac:TaxCategory"


def codes(root) -> set:
    return {f.code for f in run(root)}


@pytest.mark.parametrize("path, value, rule", [
    (TAXLEVEL, "O-99", "FAJ26"),
    (TAXLEVEL, "O-13;O-06", "FAJ26"),
    (S + "/cac:PartyTaxScheme/cac:TaxScheme/cbc:ID", "99", "FAJ40"),
    (SADDR + "/cbc:ID", "11999", "FAJ09"),
    (SADDR + "/cbc:CountrySubentityCode", "01", "FAJ12"),
    ("cbc:CustomizationID", "99", "FAD02"),
    ("cac:PaymentMeans/cbc:ID", "3", "FAN02"),
    ("cac:PaymentMeans/cbc:PaymentMeansCode", "999", "FAN03"),
    (L + "/{Q}/@unitCode", "XXXX", "FAV05"),
    (CATEGORY + "/cac:TaxScheme/cbc:ID", "99", "FAX16"),
    (CATEGORY + "/cbc:Percent", "17.00", "FAX14"),
    ("cac:TaxTotal/cbc:TaxAmount/@currencyID", "USD", "FAS03"),
])
def test_value_outside_the_toolbox_list(path, value, rule):
    root = healthy("invoice")
    assert rule not in codes(root)
    assert rule in codes(mutate(root, [("set", path, value)], "F"))


def test_allowed_responsibilities_pass():
    root = mutate(healthy("invoice"), [("set", TAXLEVEL, "O-13;O-15;O-23;O-47;R-99-PN")], "F")
    assert "FAJ26" not in codes(root)


def test_fau04_includes_the_base_of_zero_rate_lines():
    """Una línea exenta (IVA 0 %) suma su base: dejarla fuera de TaxExclusiveAmount es FAU04."""
    root = healthy("invoice")
    line = root.find("cac:InvoiceLine", NSX)
    exempt = copy.deepcopy(line)
    exempt.find("cbc:ID", NSX).text = str(len(root.findall("cac:InvoiceLine", NSX)) + 1)
    exempt.find("cac:TaxTotal/cac:TaxSubtotal/cbc:TaxAmount", NSX).text = "0.00"
    line.addnext(exempt)
    assert "FAU04" in codes(root)                                          # la cabecera aún no suma la base exenta
    total = root.find("cac:LegalMonetaryTotal/cbc:TaxExclusiveAmount", NSX)
    total.text = f"{float(total.text) + float(exempt.find('cac:TaxTotal/cac:TaxSubtotal/cbc:TaxableAmount', NSX).text):.2f}"
    assert "FAU04" not in codes(root)



def ensure(root, path: str, value: str) -> None:
    """Pone ``value`` en ``path`` (con los marcadores de invoice.Ctx), creando los elementos o atributos que falten."""
    if "{" in path:
        path = path.format(**invoice.Ctx(root, None, {}).v)
    colombia = "IdentificationCode='CO'" in path
    node = root
    while "[" in path:                                            # fuera los predicados, de adentro hacia afuera
        path = re.sub(r"\[[^\[\]]*\]", "", path)
    for step in path.split("/"):
        if step.startswith("@"):
            node.set(step[1:], value)
            return
        prefix, name = step.split(":")
        child = node.find(step, NSX)
        node = child if child is not None else etree.SubElement(node, "{%s}%s" % (NSX[prefix], name))
        if colombia and name in ("Address", "RegistrationAddress", "DeliveryAddress"):
            if node.find("cac:Country/cbc:IdentificationCode", NSX) is None:
                ensure(node, "cac:Country/cbc:IdentificationCode", "CO")
    node.text = value


@pytest.mark.parametrize("base", sorted(lists.REGISTRY))
def test_every_table_rule_fires(base):
    path, bad, companion = lists.REGISTRY[base]
    pre = next(p for p in ("F", "D", "C") if invoice.ids_for(base, p))
    if "'DebitNote'" in path:
        pre = "D"
    root = healthy(KINDS[pre])
    if companion:
        ensure(root, *companion)
    ensure(root, path, bad)
    got = codes(root)
    assert set(invoice.ids_for(base, pre)) <= got, got


def test_fav06_multiplies_price_by_base_quantity():
    """Anexo 1.9: valor de la línea = PriceAmount × BaseQuantity (cantidad sobre la que aplica el precio)."""
    root = mutate(healthy("invoice"), [("set", L + "/{Q}", "2"), ("set", L + "/cac:Price/cbc:BaseQuantity", "2"),
                                       ("set", L + "/cac:Price/cbc:PriceAmount", "100"), ("set", L + "/cbc:LineExtensionAmount", "200")], "F")
    assert "FAV06" not in codes(root)


@pytest.mark.parametrize("children, valid", [("FirstName FamilyName MiddleName", True), ("FirstName MiddleName FamilyName", False)])
def test_zb01_person_element_order(children, valid):
    """El XSD de UBL 2.1 exige el apellido (FamilyName) antes del segundo nombre (MiddleName)."""
    root = healthy("invoice")
    party = root.find("cac:AccountingCustomerParty/cac:Party", NSX)
    for old in party.findall("cac:Person", NSX):
        party.remove(old)
    person = etree.SubElement(party, "{%s}Person" % NSX["cac"])
    for name in children.split():
        etree.SubElement(person, "{%s}%s" % (NSX["cbc"], name)).text = "Ana"
    assert ("ZB01" not in {f.code for f in transport.check_schema(root)}) is valid
