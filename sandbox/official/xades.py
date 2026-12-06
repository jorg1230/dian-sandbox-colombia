"""Firma XAdES-EPES del documento (reglas DC del numeral 8.7 y condiciones de la sección 10 del anexo técnico 1.9).

Se comprueba lo que la DIAN comprueba y se puede comprobar sin salir a internet: estructura de cada grupo, algoritmos permitidos,
los tres resúmenes de ``SignedInfo``, el valor de la firma, el certificado de ``KeyInfo`` (vigencia al momento de firmar, atributos,
algoritmo), el resumen y los datos del certificado en ``SigningCertificate``, la política de firma y el rol del firmante.

No se puede comprobar aquí: que el certificado lo emita una entidad acreditada por la ONAC (DC37-DC39, DC44-DC46, ZD05/ZD06) ni que
no esté revocado (ZD04). DC25 pide tres ``Cert`` (firmante, subordinada, raíz): el anexo lo dice, pero no está confirmado que la DIAN
lo haga cumplir, así que se informa como notificación y no como rechazo.
"""
from __future__ import annotations

import base64
import binascii
import copy
import hashlib
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from . import certs, finding, make, message

NS = {"ext": "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2",
      "ds": "http://www.w3.org/2000/09/xmldsig#", "xades": "http://uri.etsi.org/01903/v1.3.2#"}
SIGNATURE_PATH = "/*/ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature"

C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
SIGNATURE_ALGORITHMS = {"http://www.w3.org/2001/04/xmldsig-more#rsa-sha256", "http://www.w3.org/2001/04/xmldsig-more#rsa-sha384",
                        "http://www.w3.org/2001/04/xmldsig-more#rsa-sha512"}
DIGEST_ALGORITHMS = {"http://www.w3.org/2001/04/xmlenc#sha256": "sha256", "http://www.w3.org/2001/04/xmldsig-more#sha384": "sha384",
                     "http://www.w3.org/2001/04/xmlenc#sha512": "sha512"}
POLICY_URL = "https://facturaelectronica.dian.gov.co/politicadefirma/v2/politicadefirmav2.pdf"
POLICY_SHA256 = "dMoMvtcG5aIzgYo0tIsSQeVJBDnUnfSOfBpxXrmor0Y="
POLICY_DIGESTS = {"http://www.w3.org/2001/04/xmlenc#sha256", "http://www.w3.org/2001/04/xmlenc#sha512"}
ROLES = {"supplier", "third party", "thirdparty"}
CLOCK_SKEW = timedelta(minutes=5)          # la hora de firma no puede ser posterior a la del sistema (DC24); se tolera un desfase de relojes
SHA2_ONLY_FROM = datetime(2016, 10, 1, tzinfo=timezone.utc)      # numeral 10.14: desde esa fecha el certificado no puede usar SHA-1


def _hash(name: str, data: bytes) -> bytes:
    return hashlib.new(name, data).digest()


def _c14n(node, algorithm: str = C14N) -> bytes:
    from lxml import etree
    return etree.tostring(node, method="c14n", exclusive="exc-c14n" in algorithm, with_comments="WithComments" in algorithm)


def _text(node) -> str:
    return "".join((node.text or "").split()) if node is not None else ""


def _once(parent, path: str, rule: str, out: list):
    """Único hijo en ``path``; si falta o se repite, rechazo con la regla de grupo (``El grupo no se reportó una vez``)."""
    found = parent.xpath(path, namespaces=NS) if parent is not None else []
    if len(found) != 1:
        out.append(finding(rule, f"se encontraron {len(found)}"))
        return found[0] if found else None
    return found[0]


def _dn_parts(name: str) -> set[str]:
    return {part.strip().lower().replace(" ", "") for part in (name or "").replace("\n", ",").split(",") if part.strip()}


def _signing_time(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat((text or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else None            # xsd:dateTime sin zona horaria no sirve para comparar con el reloj legal


def _reference_checks(root, signed_info, out: list) -> None:
    """Las tres referencias de SignedInfo: documento completo (DC05-DC09), KeyInfo (DC10-DC12) y SignedProperties (DC13-DC15)."""
    ids = {n.get("Id"): n for n in root.iter() if isinstance(n.tag, str) and n.get("Id")}
    refs = signed_info.findall("ds:Reference", NS)
    groups = {"doc": [r for r in refs if r.get("URI", None) in ("", None)],
              "key": [r for r in refs if (ids.get((r.get("URI") or "")[1:]) is not None
                                          and ids[(r.get("URI") or "")[1:]].tag == "{%s}KeyInfo" % NS["ds"])],
              "props": [r for r in refs if (ids.get((r.get("URI") or "")[1:]) is not None
                                            and ids[(r.get("URI") or "")[1:]].tag == "{%s}SignedProperties" % NS["xades"])]}
    for kind, (miss, algo, dig) in {"doc": ("DC05", "DC08", "DC09"), "key": ("DC10", "DC11", "DC12"), "props": ("DC13", "DC14", "DC15")}.items():
        if len(groups[kind]) != 1:
            out.append(finding(miss, f"se encontraron {len(groups[kind])} referencias de este tipo"))
            continue
        ref = groups[kind][0]
        uri = ref.get("URI") or ""
        if kind == "doc":
            transforms = [t.get("Algorithm") for t in ref.findall("ds:Transforms/ds:Transform", NS)]
            if len(ref.findall("ds:Transforms", NS)) != 1:
                out.append(finding("DC06"))
            elif ENVELOPED not in transforms:
                out.append(finding("DC07", f"Algorithm: {transforms}"))
        method = ref.find("ds:DigestMethod", NS)
        alg = method.get("Algorithm") if method is not None else ""
        if alg not in DIGEST_ALGORITHMS:
            out.append(finding(algo, f"Algorithm: {alg}"))
            continue
        try:
            expected = base64.b64decode(_text(ref.find("ds:DigestValue", NS)), validate=True)
        except (binascii.Error, ValueError):
            out.append(finding(dig, "DigestValue no es base64"))
            continue
        if kind == "doc":
            work = copy.deepcopy(root)
            for victim in work.xpath(SIGNATURE_PATH, namespaces=NS):
                victim.getparent().remove(victim)
            target = work
        else:
            target = ids[uri[1:]]
        if _hash(DIGEST_ALGORITHMS[alg], _c14n(target)) != expected:
            out.append(finding(dig, f"referencia «{uri or 'documento completo'}»"))


def _signature_value(sig, signed_info, cert, out: list) -> None:
    method = signed_info.find("ds:SignatureMethod", NS)
    alg = method.get("Algorithm") if method is not None else ""
    if alg not in SIGNATURE_ALGORITHMS:
        out.append(finding("DC04", f"Algorithm: {alg}"))
        return
    digest = {"sha256": hashes.SHA256, "sha384": hashes.SHA384, "sha512": hashes.SHA512}[alg[-6:]]()
    try:
        value = base64.b64decode(_text(sig.find("ds:SignatureValue", NS)), validate=True)
        cert.public_key().verify(value, _c14n(signed_info), padding.PKCS1v15(), digest)
    except (InvalidSignature, binascii.Error, ValueError, TypeError):
        out.append(finding("DC16"))


def _certificate(sig, out: list):
    key_info = _once(sig, "ds:KeyInfo", "DC17", out)
    data = _once(key_info, "ds:X509Data", "DC18", out) if key_info is not None else None
    if data is None:
        return None
    nodes = data.findall("ds:X509Certificate", NS)
    try:
        return x509.load_der_x509_certificate(base64.b64decode(_text(nodes[0]), validate=True))
    except (IndexError, binascii.Error, ValueError):
        out.append(finding("DC19", "ds:X509Certificate ausente o ilegible"))
        return None


def _certificate_standard(cert, out: list) -> None:
    """ZE01 (numeral 10.14): desde el 2016-10-01 el certificado no puede estar firmado con SHA-1."""
    try:
        name = cert.signature_hash_algorithm.name
    except Exception:                                             # noqa: BLE001 - algoritmos sin resumen (p. ej. Ed25519) tampoco son RSA-SHA2
        name = ""
    if cert.not_valid_before_utc >= SHA2_ONLY_FROM and name not in ("sha256", "sha384", "sha512"):
        out.append(finding("ZE01", f"el certificado se firmó con «{name or 'sin resumen'}»"))


def _signing_certificate(props, cert, out: list) -> None:
    holder = _once(props, "xades:SigningCertificate", "DC25", out)
    if holder is None:
        return
    items = holder.findall("xades:Cert", NS)
    if len(items) < 3:
        out.append(make("DC25", "N", message("DC25"), f"trae {len(items)} Cert; el anexo describe tres (firmante, subordinada, raíz)"))
    if not items:
        out.append(finding("DC26"))
        return
    first = items[0]
    digest = _once(first, "xades:CertDigest", "DC27", out)
    if digest is not None:
        method = digest.find("ds:DigestMethod", NS)
        alg = method.get("Algorithm") if method is not None else ""
        if alg not in DIGEST_ALGORITHMS:
            out.append(finding("DC28", f"Algorithm: {alg}"))
        elif cert is not None and _text(digest.find("ds:DigestValue", NS)) != base64.b64encode(
                _hash(DIGEST_ALGORITHMS[alg], cert.public_bytes(serialization.Encoding.DER))).decode():
            out.append(finding("DC29"))
    serial = _once(first, "xades:IssuerSerial", "DC30", out)
    if serial is not None and cert is not None:
        name = (serial.findtext("ds:X509IssuerName", namespaces=NS) or "").strip()
        if _dn_parts(name) not in (_dn_parts(cert.issuer.rfc4514_string()), _dn_parts(cert.subject.rfc4514_string())):
            out.append(finding("DC31", f"X509IssuerName: {name}"))
        if (serial.findtext("ds:X509SerialNumber", namespaces=NS) or "").strip() != str(cert.serial_number):
            out.append(finding("DC32", f"X509SerialNumber: {serial.findtext('ds:X509SerialNumber', namespaces=NS)}; certificado: {cert.serial_number}"))
    for extra, (alg_rule, _dig_rule) in zip(items[1:3], (("DC35", "DC36"), ("DC42", "DC43")), strict=False):
        method = extra.find("xades:CertDigest/ds:DigestMethod", NS)
        if method is None or method.get("Algorithm") not in DIGEST_ALGORITHMS:
            out.append(finding(alg_rule))


def _policy(props, out: list) -> None:
    ident = _once(props, "xades:SignaturePolicyIdentifier", "DC47", out)
    pol = _once(ident, "xades:SignaturePolicyId", "DC48", out) if ident is not None else None
    if pol is None:
        return
    sig_id = _once(pol, "xades:SigPolicyId", "DC49", out)
    if sig_id is not None and _text(sig_id.find("xades:Identifier", NS)) != POLICY_URL:
        out.append(finding("DC50", f"Identifier: {_text(sig_id.find('xades:Identifier', NS))}"))
    pol_hash = _once(pol, "xades:SigPolicyHash", "DC51", out)
    if pol_hash is not None:
        method = pol_hash.find("ds:DigestMethod", NS)
        alg = method.get("Algorithm") if method is not None else ""
        if alg not in POLICY_DIGESTS:
            out.append(finding("DC52", f"Algorithm: {alg}"))
        elif alg.endswith("sha256") and _text(pol_hash.find("ds:DigestValue", NS)) != POLICY_SHA256:
            out.append(finding("DC53", "el resumen no es el de la política de firma v2 de la DIAN"))


def _role(props, out: list) -> None:
    role = _once(props, "xades:SignerRole", "DC54", out)
    claimed = _once(role, "xades:ClaimedRoles", "DC55", out) if role is not None else None
    if claimed is not None and (claimed.findtext("xades:ClaimedRole", namespaces=NS) or "").strip() not in ROLES:
        out.append(finding("DC56", f"ClaimedRole: {claimed.findtext('xades:ClaimedRole', namespaces=NS)}"))


def check(root, now: datetime | None = None) -> list:
    """Hallazgos oficiales de la firma de un documento UBL. Vacío = cumple lo que se puede comprobar sin la DIAN."""
    now = now or datetime.now(timezone.utc)
    sigs = root.xpath(SIGNATURE_PATH, namespaces=NS)
    if not sigs:
        return [finding("ZD01", "no hay ds:Signature en ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent")]
    sig, out = sigs[0], []
    signed_info = _once(sig, "ds:SignedInfo", "DC02", out)
    if signed_info is None:
        return out
    c14n = signed_info.find("ds:CanonicalizationMethod", NS)
    if c14n is None or c14n.get("Algorithm") != C14N:
        out.append(finding("DC03", f"Algorithm: {c14n.get('Algorithm') if c14n is not None else 'ausente'}"))
    _reference_checks(root, signed_info, out)
    cert = _certificate(sig, out)
    if cert is not None:
        _signature_value(sig, signed_info, cert, out)
        _certificate_standard(cert, out)
    obj = _once(sig, "ds:Object", "DC20", out)
    qualifying = _once(obj, "xades:QualifyingProperties", "DC21", out) if obj is not None else None
    signed = _once(qualifying, "xades:SignedProperties", "DC22", out) if qualifying is not None else None
    props = _once(signed, "xades:SignedSignatureProperties", "DC23", out) if signed is not None else None
    if props is None:
        return out
    moment = _signing_time(props.findtext("xades:SigningTime", namespaces=NS))
    if moment is None or moment > now + CLOCK_SKEW:
        out.append(finding("DC24", f"SigningTime: {props.findtext('xades:SigningTime', namespaces=NS)}"))
    if cert is not None:
        out += certs.check(cert, "ZD", moment or now)
    _signing_certificate(props, cert, out)
    _policy(props, out)
    _role(props, out)
    return out
