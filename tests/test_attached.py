"""Contenedor AttachedDocument (el que Odoo envía al adquirente): factura firmada + respuesta de la DIAN en un solo XML."""
import os

import pytest

from sandbox import ubl

XML = open(os.path.join(os.path.dirname(__file__), "fixtures", "attached_document.xml"), "rb").read()
ISSUER, PARENT = "932493125", "SETP992500318"          # NIT emisor y factura contenida en el material de prueba


def check(xml=XML, accepted=True, external=False, issuer=ISSUER):
    parsed, root, findings = ubl.parse(xml)
    assert parsed is not None, findings
    ctx = {"settings": {"issuer_nit": issuer, "verify_signature": "1", "allow_external_references": "1" if external else "0"},
           "ranges": [], "accepted_by_number": lambda n: {"kind": "invoice"} if accepted else None,
           "accepted_by_uuid": lambda u: None, "has_event": lambda *a: False}
    more, _ = ubl.validate(parsed, root, ctx)
    return parsed, {f.code: f for f in findings + more}


def errors(found):
    return sorted(code for code, f in found.items() if f.severity == "error")


def test_container_is_read_with_its_parent_document():
    parsed, found = check()
    assert parsed.kind == "attached_document" and parsed.reference_number == PARENT and parsed.issuer_nit == ISSUER
    assert parsed.environment == "2" and parsed.customer_id and parsed.reference_uuid
    assert parsed.uuid == ""                              # el UUID es del documento contenido, no del contenedor
    assert errors(found) == [], found


def test_container_must_point_to_an_accepted_document():
    assert errors(check(accepted=False)[1]) == ["SBX-AD-004"]
    assert errors(check(accepted=False, external=True)[1]) == []        # viene de otro sistema


def test_container_for_another_issuer_is_refused():
    assert "SBX-NIT-001" in errors(check(issuer="900000001")[1])


@pytest.mark.parametrize("old, new, code", [
    (b"<cbc:ParentDocumentID>SETP992500318<", b"<cbc:ParentDocumentID>SETP999999999<", "SBX-AD-002"),     # no es el documento contenido
    (b"<cbc:DocumentType>ApplicationResponse<", b"<cbc:DocumentType>Otro<", None),                          # solo cambia una etiqueta
])
def test_tampered_container_is_refused(old, new, code):
    assert XML.count(old) == 1
    found = check(XML.replace(old, new))[1]
    assert "SBX-SIG-001" in errors(found) or "SBX-SIG-002" in errors(found) or any(c.startswith("SBX-SIG") for c in errors(found)), found
    if code:
        assert code in errors(found), found
