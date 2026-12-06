"""Reglas DC/ZD/ZE de la firma: cada una debe saltar al alterar justo ese elemento, y un documento de Odoo bien firmado solo da DC25 (notificación)."""
import copy
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from lxml import etree

from sandbox.official import xades

FIXTURES = Path(__file__).parent / "fixtures" / "odoo"
KINDS = ["invoice", "credit_note", "debit_note", "support_document", "support_adjustment", "attached_document", "event"]
NS = xades.NS


def load(kind="invoice"):
    return etree.fromstring((FIXTURES / f"{kind}.xml").read_bytes())


def codes(root, now=None):
    return {f.code for f in xades.check(root, now)}


def node(root, path):
    return root.xpath(SIG + "/" + path, namespaces=NS)[0]


SIG = xades.SIGNATURE_PATH


@pytest.mark.parametrize("kind", KINDS)
def test_documents_signed_by_odoo_only_get_the_chain_notification(kind):
    findings = xades.check(load(kind))
    assert [(f.code, f.severity) for f in findings] == [("DC25", "warning")]


def test_content_changed_after_signing_breaks_the_document_digest():
    root = load()
    root.xpath("//cbc:ID", namespaces={"cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"})[0].text = "X1"
    assert "DC09" in codes(root)


def test_tampered_signature_value():
    root = load()
    value = node(root, "ds:SignatureValue")
    value.text = ("A" if value.text[0] != "A" else "B") + value.text[1:]
    assert "DC16" in codes(root)


@pytest.mark.parametrize("path,attr,new,rule", [
    ("ds:SignedInfo/ds:CanonicalizationMethod", "Algorithm", "http://www.w3.org/2001/10/xml-exc-c14n#", "DC03"),
    ("ds:SignedInfo/ds:SignatureMethod", "Algorithm", "http://www.w3.org/2000/09/xmldsig#rsa-sha1", "DC04"),
    ("ds:SignedInfo/ds:Reference[1]/ds:Transforms/ds:Transform", "Algorithm", "http://www.w3.org/2001/10/xml-exc-c14n#", "DC07"),
    ("ds:SignedInfo/ds:Reference[1]/ds:DigestMethod", "Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1", "DC08"),
    ("ds:SignedInfo/ds:Reference[2]/ds:DigestMethod", "Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1", "DC11"),
    ("ds:SignedInfo/ds:Reference[3]/ds:DigestMethod", "Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1", "DC14"),
    ("ds:Object/xades:QualifyingProperties/xades:SignedProperties/xades:SignedSignatureProperties/xades:SigningCertificate/xades:Cert/"
     "xades:CertDigest/ds:DigestMethod", "Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1", "DC28"),
    ("ds:Object/xades:QualifyingProperties/xades:SignedProperties/xades:SignedSignatureProperties/xades:SignaturePolicyIdentifier/"
     "xades:SignaturePolicyId/xades:SigPolicyHash/ds:DigestMethod", "Algorithm", "http://www.w3.org/2000/09/xmldsig#sha1", "DC52"),
])
def test_attribute_values(path, attr, new, rule):
    root = load()
    node(root, path).set(attr, new)
    assert rule in codes(root)


SSP = "ds:Object/xades:QualifyingProperties/xades:SignedProperties/xades:SignedSignatureProperties/"


@pytest.mark.parametrize("path,text,rule", [
    (SSP + "xades:SigningCertificate/xades:Cert/xades:CertDigest/ds:DigestValue", "AAAA", "DC29"),
    (SSP + "xades:SigningCertificate/xades:Cert/xades:IssuerSerial/ds:X509IssuerName", "CN=otro", "DC31"),
    (SSP + "xades:SigningCertificate/xades:Cert/xades:IssuerSerial/ds:X509SerialNumber", "1", "DC32"),
    (SSP + "xades:SignaturePolicyIdentifier/xades:SignaturePolicyId/xades:SigPolicyId/xades:Identifier", "https://example.com/p.pdf", "DC50"),
    (SSP + "xades:SignaturePolicyIdentifier/xades:SignaturePolicyId/xades:SigPolicyHash/ds:DigestValue", "AAAA", "DC53"),
    (SSP + "xades:SignerRole/xades:ClaimedRoles/xades:ClaimedRole", "buyer", "DC56"),
    ("ds:KeyInfo/ds:X509Data/ds:X509Certificate", "bm8gZXMgdW4gY2VydGlmaWNhZG8=", "DC19"),
])
def test_text_values(path, text, rule):
    root = load()
    node(root, path).text = text
    assert rule in codes(root)


@pytest.mark.parametrize("path,rule", [
    ("ds:KeyInfo", "DC17"), ("ds:KeyInfo/ds:X509Data", "DC18"), ("ds:Object", "DC20"),
    ("ds:Object/xades:QualifyingProperties", "DC21"),
    ("ds:Object/xades:QualifyingProperties/xades:SignedProperties", "DC22"),
    (SSP.rstrip("/"), "DC23"),
    (SSP + "xades:SigningCertificate", "DC25"),
    (SSP + "xades:SigningCertificate/xades:Cert/xades:CertDigest", "DC27"),
    (SSP + "xades:SigningCertificate/xades:Cert/xades:IssuerSerial", "DC30"),
    (SSP + "xades:SignaturePolicyIdentifier", "DC47"),
    (SSP + "xades:SignaturePolicyIdentifier/xades:SignaturePolicyId/xades:SigPolicyId", "DC49"),
    (SSP + "xades:SignaturePolicyIdentifier/xades:SignaturePolicyId/xades:SigPolicyHash", "DC51"),
    (SSP + "xades:SignerRole", "DC54"),
    (SSP + "xades:SignerRole/xades:ClaimedRoles", "DC55"),
    ("ds:SignedInfo/ds:Reference[1]/ds:Transforms", "DC06"),
])
def test_a_missing_group_is_reported_with_its_own_rule(path, rule):
    root = load()
    victim = node(root, path)
    victim.getparent().remove(victim)
    assert rule in codes(root)


def test_a_missing_reference_is_reported():
    for index, rule in ((1, "DC05"), (2, "DC10"), (3, "DC13")):
        root = load()
        victim = node(root, f"ds:SignedInfo/ds:Reference[{index}]")
        victim.getparent().remove(victim)
        assert rule in codes(root)


def test_no_signature_means_no_signing_certificate():
    root = load()
    victim = node(root, "ds:KeyInfo").getparent()
    victim.getparent().remove(victim)
    assert codes(root) == {"ZD01"}


def test_signing_time_must_be_a_past_datetime_with_time_zone():
    path = SSP + "xades:SigningTime"
    for bad in ("2999-01-01T00:00:00-05:00", "2026-11-20T10:30:00", "ayer"):
        root = load()
        node(root, path).text = bad
        assert "DC24" in codes(root), bad
    root = load()
    when = datetime.fromisoformat(node(root, path).text)
    assert "DC24" not in codes(root, now=when + timedelta(seconds=1))
    assert "DC24" in codes(root, now=when - timedelta(days=1))


def test_certificate_must_be_valid_when_the_document_was_signed():
    root = load()
    node(root, SSP + "xades:SigningTime").text = "2000-01-01T00:00:00-05:00"
    assert "ZD02" in codes(root)


def test_chain_notification_goes_away_with_three_certs():
    root = load()
    holder = node(root, SSP + "xades:SigningCertificate")
    for _ in range(2):
        holder.append(copy.deepcopy(holder[0]))
    assert codes(root) == {"DC15"}          # sin DC25; el único cambio es el resumen de SignedProperties, que ya no coincide


def test_certificate_not_yet_valid_at_the_signing_time_is_rejected():
    root = load()
    node(root, SSP + "xades:SigningTime").text = "2100-01-01T00:00:00-05:00"
    assert {"ZD02", "DC24"} <= codes(root)


def test_the_certificate_the_simulator_issues_comes_with_a_three_level_chain():
    from cryptography.hazmat.primitives.serialization import pkcs12

    from sandbox.pki import generate_p12
    p12, _ = generate_p12("900000001", "Prueba", "x")
    _key, leaf, extra = pkcs12.load_key_and_certificates(p12, b"x")
    assert len(extra) == 2
    sub = next(c for c in extra if c.subject == leaf.issuer)
    root = next(c for c in extra if c.subject == sub.issuer)
    assert root.subject == root.issuer
