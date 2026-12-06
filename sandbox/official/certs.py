"""Certificado de conexión (serie ZC) y de firma (serie ZD) según el numeral 8.8 del anexo técnico.

Lo que se puede comprobar sin salir a internet: vigencia, atributos (firma digital para la conexión, no repudio para firmar),
punto de distribución de la lista de revocados y que no sea autofirmado. Lo que NO se puede: consultar la lista de revocados
ni validar la cadena hasta una entidad de certificación acreditada por la ONAC; eso solo lo hace la DIAN.
"""
from __future__ import annotations

from datetime import datetime, timezone

from cryptography import x509

from . import finding


def _has_crl_point(cert: x509.Certificate) -> bool:
    try:
        return bool(cert.extensions.get_extension_for_class(x509.CRLDistributionPoints).value)
    except x509.ExtensionNotFound:
        return False


def check(cert: x509.Certificate, series: str, now: datetime | None = None) -> list:
    """Hallazgos del certificado. ``series``: ``ZC`` (conexión SOAP) o ``ZD`` (firma del documento)."""
    now = now or datetime.now(timezone.utc)
    code = lambda c, z: f"{series}{c if series == 'ZC' else z}"       # noqa: E731 - ZC01/ZD02 (vigencia), ZC02/ZD03 (CRL), …
    out = []
    if not (cert.not_valid_before_utc <= now <= cert.not_valid_after_utc):
        out.append(finding(code("01", "02"), f"vigente del {cert.not_valid_before_utc:%Y-%m-%d} al {cert.not_valid_after_utc:%Y-%m-%d}"))
    if not _has_crl_point(cert):
        out.append(finding(code("02", "03"), "el certificado no trae CRLDistributionPoints"))
    if cert.issuer == cert.subject:
        out.append(finding(code("05", "05"), "certificado autofirmado: no lo emitió una entidad de certificación"))
    try:
        usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        usage = None
    if series == "ZC" and (usage is None or not usage.digital_signature):
        out.append(finding("ZC06", "falta el uso de llave digitalSignature"))
    if series == "ZD" and (usage is None or not usage.content_commitment):
        out.append(finding("ZD07", "falta el uso de llave contentCommitment (no repudio)"))
    return out
