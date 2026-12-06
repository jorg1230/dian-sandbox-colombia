"""Constructor de sobres SOAP de prueba, independiente del cliente de Odoo: sirve para fabricar sobres correctos y con defectos."""
import base64
import hashlib
import uuid
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.serialization import Encoding, pkcs12
from lxml import etree

from sandbox.official import wss
from sandbox.pki import generate_p12

W = wss


def material(**_):
    p12, _info = generate_p12("900000001", "Prueba", "x")
    key, cert, _ = pkcs12.load_key_and_certificates(p12, b"x")
    return key, cert


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def envelope(key, cert, operation="GetStatus", path="/WcfDianCustomerServices.svc", now=None, ttl=60, ref_style="direct",
             sig_alg=None, digest_alg=None, action=None, sign_to=True, to_text=None, include_ts=True, include_bst=True, tamper_to=False):
    now = now or datetime.now(timezone.utc)
    uid = uuid.uuid4().hex
    env = etree.Element(f"{{{W.SOAP12}}}Envelope", nsmap={"soap": W.SOAP12, "wcf": "http://wcf.dian.colombia"})
    header = etree.SubElement(env, f"{{{W.SOAP12}}}Header", nsmap={"wsa": W.WSA})
    sec = etree.SubElement(header, f"{{{W.WSSE}}}Security", nsmap={"wsse": W.WSSE, "wsu": W.WSU})
    if include_ts:
        ts = etree.SubElement(sec, f"{{{W.WSU}}}Timestamp")
        etree.SubElement(ts, f"{{{W.WSU}}}Created").text = _iso(now)
        etree.SubElement(ts, f"{{{W.WSU}}}Expires").text = _iso(now + timedelta(seconds=ttl))
    der = cert.public_bytes(Encoding.DER)
    if include_bst:
        bst = etree.SubElement(sec, f"{{{W.WSSE}}}BinarySecurityToken")
        bst.set("ValueType", W.X509_TOKEN)
        bst.set("EncodingType", "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary")
        bst.set(f"{{{W.WSU}}}Id", f"X509-{uid}")
        bst.text = base64.b64encode(der).decode()
    sig = etree.SubElement(sec, f"{{{W.DS}}}Signature", nsmap={"ds": W.DS})
    si = etree.SubElement(sig, f"{{{W.DS}}}SignedInfo")
    etree.SubElement(si, f"{{{W.DS}}}CanonicalizationMethod").set("Algorithm", W.EXC_C14N)
    etree.SubElement(si, f"{{{W.DS}}}SignatureMethod").set("Algorithm", sig_alg or W.RSA_SHA256)
    ref = etree.SubElement(si, f"{{{W.DS}}}Reference")
    ref.set("URI", f"#ID-{uid}")
    tr = etree.SubElement(etree.SubElement(ref, f"{{{W.DS}}}Transforms"), f"{{{W.DS}}}Transform")
    tr.set("Algorithm", W.EXC_C14N)
    etree.SubElement(ref, f"{{{W.DS}}}DigestMethod").set("Algorithm", digest_alg or W.SHA256)
    digest = etree.SubElement(ref, f"{{{W.DS}}}DigestValue")
    value = etree.SubElement(sig, f"{{{W.DS}}}SignatureValue")
    ki = etree.SubElement(sig, f"{{{W.DS}}}KeyInfo")
    stref = etree.SubElement(ki, f"{{{W.WSSE}}}SecurityTokenReference")
    if ref_style == "direct":
        etree.SubElement(stref, f"{{{W.WSSE}}}Reference").set("URI", f"#X509-{uid}")
    elif ref_style == "thumbprint":
        kid = etree.SubElement(stref, f"{{{W.WSSE}}}KeyIdentifier")
        kid.set("ValueType", W.THUMBPRINT)
        kid.text = base64.b64encode(hashlib.sha1(der).digest()).decode()
    elif ref_style == "wrong-thumbprint":
        kid = etree.SubElement(stref, f"{{{W.WSSE}}}KeyIdentifier")
        kid.set("ValueType", W.THUMBPRINT)
        kid.text = base64.b64encode(b"x" * 20).decode()
    etree.SubElement(header, f"{{{W.WSA}}}Action").text = action or (W.ACTION_PREFIX + operation)
    to = etree.SubElement(header, f"{{{W.WSA}}}To")
    to.set(f"{{{W.WSU}}}Id", f"ID-{uid}" if sign_to else "other")
    to.text = to_text or ("http://dian-sandbox:8099" + path)
    body = etree.SubElement(etree.SubElement(env, f"{{{W.SOAP12}}}Body"), "{http://wcf.dian.colombia}" + operation)
    etree.SubElement(body, "{http://wcf.dian.colombia}trackId").text = "abc"
    h = hashlib.sha256 if (digest_alg or W.SHA256).endswith("sha256") else hashlib.sha1
    digest.text = base64.b64encode(h(W._c14n(to)).digest()).decode()
    value.text = base64.b64encode(key.sign(W._c14n(si), padding.PKCS1v15(), hashes.SHA256())).decode()
    if tamper_to:
        to.text = to.text.replace("8099", "8098")
    return etree.tostring(env)
