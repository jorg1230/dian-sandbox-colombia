"""Seguridad SOAP del servicio de la DIAN, según la política publicada en su WSDL (``WSHttpBinding_IWcfDianCustomerServices_policy``).

Esa política pide: SOAP 1.2 con WS-Addressing, transporte HTTPS con ``Timestamp``, y un token X.509 incluido en el mensaje
(``BinarySecurityToken``) que respalda con su firma el encabezado ``wsa:To``, con la suite ``Basic256Sha256`` (SHA-256 y RSA).
El simulador exige todo eso salvo HTTPS (el transporte lo pone el proxy). Una falla se devuelve como falla SOAP, como hace WCF.
"""
from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.hazmat.primitives.asymmetric import padding
from lxml import etree

from . import certs

SOAP12 = "http://www.w3.org/2003/05/soap-envelope"
WSA = "http://www.w3.org/2005/08/addressing"
WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
DS = "http://www.w3.org/2000/09/xmldsig#"
EXC_C14N = "http://www.w3.org/2001/10/xml-exc-c14n#"
RSA_SHA256 = "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256"
SHA256 = "http://www.w3.org/2001/04/xmlenc#sha256"
X509_TOKEN = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-x509-token-profile-1.0#X509v3"
THUMBPRINT = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#ThumbprintSHA1"
ACTION_PREFIX = "http://wcf.dian.colombia/IWcfDianCustomerServices/"
CLOCK_SKEW = timedelta(minutes=5)
NS = {"s": SOAP12, "a": WSA, "o": WSSE, "u": WSU, "ds": DS}


class SecurityFault(Exception):
    """Falla de seguridad del mensaje. ``code`` es el subcódigo WS-Addressing/WS-Security que WCF informaría."""

    def __init__(self, reason: str, code: str = "a:InvalidSecurity"):
        super().__init__(reason)
        self.reason, self.code = reason, code


def _c14n(node) -> bytes:
    return etree.tostring(node, method="c14n", exclusive=True, with_comments=False)


def _utc(text: str, what: str) -> datetime:
    try:
        return datetime.fromisoformat(text.strip().replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        raise SecurityFault(f"{what} no tiene un formato de fecha válido: «{text}».") from None


def verify(body: bytes, content_type: str, path: str, now: datetime | None = None) -> str:
    """Valida el sobre y devuelve el nombre de la operación. Lanza ``SecurityFault`` si algo no cumple la política."""
    now = now or datetime.now(timezone.utc)
    if "application/soap+xml" not in (content_type or "").lower():
        raise SecurityFault("El servicio solo admite SOAP 1.2: el Content-Type debe ser application/soap+xml.", "s:Sender")
    try:
        root = etree.fromstring(body, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError:
        raise SecurityFault("El cuerpo de la solicitud no es un XML SOAP válido.", "s:Sender") from None
    if root.tag != f"{{{SOAP12}}}Envelope":
        raise SecurityFault("El sobre debe ser SOAP 1.2 (http://www.w3.org/2003/05/soap-envelope).", "s:VersionMismatch")
    ops = root.xpath("/s:Envelope/s:Body/*", namespaces=NS)
    if not ops:
        raise SecurityFault("La solicitud SOAP no tiene cuerpo.", "s:Sender")
    operation = etree.QName(ops[0]).localname

    action = root.xpath("/s:Envelope/s:Header/a:Action/text()", namespaces=NS)
    if not action:
        raise SecurityFault("El mensaje no trae el encabezado wsa:Action (WS-Addressing es obligatorio).", "a:ActionNotSupported")
    if action[0].strip() != ACTION_PREFIX + operation:
        raise SecurityFault(f"El valor de wsa:Action «{action[0].strip()}» no corresponde a la operación {operation}.", "a:ActionNotSupported")
    tos = root.xpath("/s:Envelope/s:Header/a:To", namespaces=NS)
    if not tos or not (tos[0].text or "").strip():
        raise SecurityFault("El mensaje no trae el encabezado wsa:To.", "a:DestinationUnreachable")
    if urlparse(tos[0].text.strip()).path.rstrip("/").lower() != path.rstrip("/").lower():
        raise SecurityFault(f"wsa:To «{tos[0].text.strip()}» no es la dirección de este servicio ({path}).", "a:DestinationUnreachable")

    sec = root.xpath("/s:Envelope/s:Header/o:Security", namespaces=NS)
    if not sec:
        raise SecurityFault("El mensaje no trae el encabezado de seguridad (wsse:Security).")
    sec = sec[0]
    _timestamp(sec, now)
    cert = _token(sec, now)
    _signature(root, sec, cert, tos[0])
    return operation


def _timestamp(sec, now: datetime) -> None:
    ts = sec.xpath("u:Timestamp", namespaces=NS)
    if not ts:
        raise SecurityFault("Falta wsu:Timestamp en el encabezado de seguridad (la política exige IncludeTimestamp).")
    created = ts[0].xpath("u:Created/text()", namespaces=NS)
    expires = ts[0].xpath("u:Expires/text()", namespaces=NS)
    if not created or not expires:
        raise SecurityFault("wsu:Timestamp debe traer wsu:Created y wsu:Expires.")
    created, expires = _utc(created[0], "wsu:Created"), _utc(expires[0], "wsu:Expires")
    if expires < now - CLOCK_SKEW:
        raise SecurityFault(f"La marca de tiempo está vencida (venció {expires:%Y-%m-%dT%H:%M:%SZ}).", "a:MessageExpired")
    if created > now + CLOCK_SKEW:
        raise SecurityFault(f"La marca de tiempo está en el futuro ({created:%Y-%m-%dT%H:%M:%SZ}): revise el reloj del servidor.")


def _token(sec, now: datetime) -> x509.Certificate:
    bst = sec.xpath("o:BinarySecurityToken", namespaces=NS)
    if not bst:
        raise SecurityFault("Falta wsse:BinarySecurityToken con el certificado X.509 (la política lo incluye siempre al destinatario).")
    if bst[0].get("ValueType") != X509_TOKEN:
        raise SecurityFault("El BinarySecurityToken debe ser de tipo X509v3.")
    try:
        cert = x509.load_der_x509_certificate(base64.b64decode("".join((bst[0].text or "").split())))
    except Exception:
        raise SecurityFault("El BinarySecurityToken no contiene un certificado X.509 válido.") from None
    problems = certs.check(cert, "ZC", now)
    if problems:
        p = problems[0]
        raise SecurityFault(f"Regla: {p.code}, Rechazo: {p.message}", "a:FailedAuthentication")
    return cert


def _signature(root, sec, cert: x509.Certificate, to) -> None:
    sig = sec.xpath("ds:Signature", namespaces=NS)
    if not sig:
        raise SecurityFault("Falta ds:Signature: el token X.509 debe firmar el encabezado wsa:To (SignedParts de la política).")
    signed_info = sig[0].find("ds:SignedInfo", NS)
    if signed_info is None:
        raise SecurityFault("La firma no trae ds:SignedInfo.")
    if signed_info.find("ds:CanonicalizationMethod", NS).get("Algorithm") != EXC_C14N:
        raise SecurityFault("La canonicalización de la firma debe ser xml-exc-c14n.")
    if signed_info.find("ds:SignatureMethod", NS).get("Algorithm") != RSA_SHA256:
        raise SecurityFault("El algoritmo de firma debe ser rsa-sha256 (suite Basic256Sha256 de la política).")
    ids = {n.get(f"{{{WSU}}}Id"): n for n in root.iter() if n.get(f"{{{WSU}}}Id")}
    covered = False
    for ref in signed_info.findall("ds:Reference", NS):
        uri = ref.get("URI", "")
        target = ids.get(uri[1:]) if uri.startswith("#") else None
        if target is None:
            raise SecurityFault(f"La referencia «{uri}» de la firma no apunta a un elemento con wsu:Id.")
        if ref.find("ds:DigestMethod", NS).get("Algorithm") != SHA256:
            raise SecurityFault("El resumen de cada referencia debe ser sha256.")
        want = base64.b64decode("".join((ref.findtext("ds:DigestValue", namespaces=NS) or "").split()))
        if hashlib.sha256(_c14n(target)).digest() != want:
            raise SecurityFault(f"El resumen de la referencia «{uri}» no coincide: el elemento cambió después de firmarse.")
        covered = covered or target is to
    if not covered:
        raise SecurityFault("La firma debe cubrir el encabezado wsa:To (SignedParts de la política).")
    try:
        cert.public_key().verify(base64.b64decode("".join((sig[0].findtext("ds:SignatureValue", namespaces=NS) or "").split())),
                                 _c14n(signed_info), padding.PKCS1v15(), hashes.SHA256())
    except (InvalidSignature, ValueError, TypeError):
        raise SecurityFault("El valor de la firma no corresponde al certificado del BinarySecurityToken.") from None
    _key_reference(sig[0], sec, cert)


def _key_reference(sig, sec, cert: x509.Certificate) -> None:
    """KeyInfo debe apuntar al token incluido: por referencia directa (#id) o por huella SHA-1 (la política menciona la huella)."""
    ref = sig.xpath("ds:KeyInfo/o:SecurityTokenReference", namespaces=NS)
    if not ref:
        raise SecurityFault("La firma no indica con qué certificado se verifica (KeyInfo/SecurityTokenReference).")
    direct = ref[0].xpath("o:Reference/@URI", namespaces=NS)
    thumb = ref[0].xpath("o:KeyIdentifier[@ValueType='%s']/text()" % THUMBPRINT, namespaces=NS)
    if direct:
        bst_id = sec.xpath("o:BinarySecurityToken/@u:Id", namespaces=NS)
        if not bst_id or direct[0] != "#" + bst_id[0]:
            raise SecurityFault("La referencia al certificado no apunta al BinarySecurityToken del mensaje.")
    elif thumb:
        if base64.b64decode(thumb[0].strip()) != hashlib.sha1(cert.public_bytes(Encoding.DER)).digest():  # noqa: S324 - huella, no seguridad
            raise SecurityFault("La huella (ThumbprintSHA1) no corresponde al certificado del mensaje.")
    else:
        raise SecurityFault("SecurityTokenReference debe traer wsse:Reference o wsse:KeyIdentifier de huella.")
