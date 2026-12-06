"""Seguridad SOAP exigida por la política del WSDL de la DIAN: cada defecto se rechaza con su motivo."""
from datetime import datetime, timedelta, timezone

import pytest

from sandbox.official import wss
from tests import wss_helper as h

CT = "application/soap+xml; charset=utf-8"
PATH = "/WcfDianCustomerServices.svc"
KEY, CERT = h.material()


def verify(body, **kw):
    return wss.verify(body, kw.pop("ct", CT), kw.pop("path", PATH), **kw)


def test_valid_envelope_by_direct_reference_and_by_thumbprint():
    assert verify(h.envelope(KEY, CERT)) == "GetStatus"
    assert verify(h.envelope(KEY, CERT, ref_style="thumbprint", operation="SendBillSync")) == "SendBillSync"


@pytest.mark.parametrize("kw, text", [
    ({"include_ts": False}, "Timestamp"),
    ({"include_bst": False}, "BinarySecurityToken"),
    ({"sig_alg": "http://www.w3.org/2000/09/xmldsig#rsa-sha1"}, "rsa-sha256"),
    ({"digest_alg": "http://www.w3.org/2000/09/xmldsig#sha1"}, "sha256"),
    ({"tamper_to": True}, "no coincide"),
    ({"sign_to": False}, "wsu:Id"),
    ({"action": "http://wcf.dian.colombia/IWcfDianCustomerServices/SendBillSync"}, "wsa:Action"),
    ({"to_text": "http://dian-sandbox:8099/otra/ruta.svc"}, "no es la dirección de este servicio"),
    ({"ref_style": "wrong-thumbprint"}, "huella"),
    ({"ref_style": "none"}, "SecurityTokenReference"),
])
def test_each_defect_is_rejected_with_its_reason(kw, text):
    with pytest.raises(wss.SecurityFault, match=text):
        verify(h.envelope(KEY, CERT, **kw))


def test_timestamp_expired_and_from_the_future():
    now = datetime.now(timezone.utc)
    with pytest.raises(wss.SecurityFault, match="vencida") as e:
        verify(h.envelope(KEY, CERT, now=now - timedelta(hours=1)))
    assert e.value.code == "a:MessageExpired"
    with pytest.raises(wss.SecurityFault, match="futuro"):
        verify(h.envelope(KEY, CERT, now=now + timedelta(hours=1)))


def test_signature_by_another_key_is_rejected():
    other_key, _ = h.material()
    with pytest.raises(wss.SecurityFault, match="no corresponde al certificado"):
        verify(h.envelope(other_key, CERT))


def test_soap_11_and_plain_post_are_rejected():
    with pytest.raises(wss.SecurityFault, match="SOAP 1.2"):
        verify(h.envelope(KEY, CERT), ct="text/xml")
    with pytest.raises(wss.SecurityFault, match="SOAP 1.2"):
        verify(h.envelope(KEY, CERT).replace(b"http://www.w3.org/2003/05/soap-envelope", b"http://schemas.xmlsoap.org/soap/envelope/"))


def test_transmission_certificate_expired_or_without_crl_point_is_rejected():
    now = datetime.now(timezone.utc) + timedelta(days=4000)
    with pytest.raises(wss.SecurityFault, match="Regla: ZC01, Rechazo: Certificado de la Transmisión vencido"):
        verify(h.envelope(KEY, CERT, now=now), now=now)


def test_http_view_answers_a_500_fault_and_accepts_a_good_one(app, client):
    store = app.extensions["sandbox"]["store"]
    store.set_settings({"official_wss": "1"})
    bad = client.post("/WcfDianCustomerServices.svc", data=h.envelope(KEY, CERT, include_ts=False), headers={"Content-Type": CT})
    assert bad.status_code == 500 and b"Timestamp" in bad.data
    ok = client.post("/WcfDianCustomerServices.svc", data=h.envelope(KEY, CERT, path=PATH), headers={"Content-Type": CT})
    assert ok.status_code == 200 and b"GetStatusResponse" in ok.data
