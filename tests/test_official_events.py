"""Reglas AA* y LGC* de los eventos, sobre el acuse de recibo que genera Odoo (tests/fixtures/odoo/event.xml, PIN 48868)."""
import hashlib
from pathlib import Path

import pytest
from lxml import etree

from sandbox import ubl
from sandbox.official import events

XML = (Path(__file__).parent / "fixtures" / "odoo" / "event.xml").read_bytes()
PIN = "48868"


def run(edit=None, previous=(), found=None, pin=PIN):
    root = etree.fromstring(XML)
    if edit:
        path, value = edit
        node = root.xpath(path, namespaces=ubl.NS)[0]
        if value is None:
            node.getparent().remove(node)
        elif isinstance(node, str):
            node.getparent().set(node.attrname, value)
        else:
            node.text = value
    parsed, root, _ = ubl.parse(etree.tostring(root))
    ctx = {"accepted_by_uuid": lambda u: found, "has_event": lambda u, code: code in previous}
    return {f.code for f in events.check(parsed, root, ctx, pin)}


def test_odoo_event_is_clean():
    assert run() == set()


def test_cude_formula_matches_the_annex_example():
    text = "12019-04-3019:48:50-05:0099998888800197268030FE1230111111"
    assert hashlib.sha384(text.encode()).hexdigest().startswith("0d91ba25b01f5e7dbda870a11b274501")


RESPONSE = "cac:DocumentResponse/cac:Response/"
PERSON = "cac:DocumentResponse/cac:IssuerParty/cac:Person/"


@pytest.mark.parametrize("path, value, rule", [
    ("cbc:UBLVersionID", "UBL 2.0", "AAD01"),
    ("cbc:ProfileID", "otro", "AAD03"),
    ("cbc:ID", "999", "AAD06"),
    ("cbc:IssueDate", "2020-01-01", "AAD09e"),
    ("cbc:UUID/@schemeID", "1", "AAD07"),
    (RESPONSE + "cbc:ResponseCode", "099", "AAH03"),
    (PERSON + "cbc:FirstName", None, "AAH15"),
    (PERSON + "cbc:ID/@schemeName", "99", "AAH19"),
    ("cac:SenderParty/cac:PartyTaxScheme/cbc:CompanyID/@schemeID", "9", "AAF07b"),
    ("cac:ReceiverParty/cac:PartyTaxScheme/cbc:RegistrationName", None, "AAG03"),
])
def test_event_field_rules(path, value, rule):
    assert rule in run((path, value))


def test_wrong_number_of_the_referenced_document():
    assert "AAH06" in run(found={"number": "OTRO1", "kind": "invoice"})


CODE = RESPONSE + "cbc:ResponseCode"


@pytest.mark.parametrize("code, previous, rule", [
    ("030", ("030",), "LGC01"),
    ("031", ("030", "032", "033"), "LGC02"),
    ("031", (), "LGC03"),
    ("033", ("030", "032", "031"), "LGC04"),
    ("034", ("030", "032", "033"), "LGC05"),
    ("033", ("030", "032", "034"), "LGC07"),
    ("032", (), "LGC09"),
    ("033", ("030",), "LGC12"),
    ("033", ("032",), "LGC13"),
    ("034", ("030",), "LGC14"),
])
def test_event_order_rules(code, previous, rule):
    assert rule in run((CODE, code), previous)


def test_valid_acceptance_chain():
    assert not {r for r in run((CODE, "033"), ("030", "032")) if r.startswith("LGC")}
