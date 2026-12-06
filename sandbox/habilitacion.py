"""Habilitación por modo de operación: software registrado, set de pruebas, estado y numeración autorizada.

La DIAN registra un software por modo (facturación, documento soporte, nómina electrónica); cada uno tiene su ID, su PIN y su TestSetId y
su propio set de pruebas. Solo un modo habilitado puede enviar al servicio de producción, y lo hace con numeración autorizada y asociada
al software. Estas reglas valen con ``strict_habilitation`` activo (por omisión); apagado, el simulador se comporta como antes.

No son las reglas oficiales de la DIAN: son un modelo propio del proceso público (registro, set de pruebas, habilitado, solicitud de
numeración y asociación de prefijos) para que el software contable ensaye el recorrido completo.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone

MODES = ("invoice", "support", "payroll")
MODE_LABELS = {"invoice": "Facturación electrónica", "support": "Documento soporte", "payroll": "Nómina electrónica"}

MODE_OF_KIND = {
    "invoice": "invoice", "credit_note": "invoice", "debit_note": "invoice",
    "support_document": "support", "support_adjustment": "support",
    "payroll": "payroll", "payroll_adjustment": "payroll",
}

SUPPORT_KINDS = ("support_document", "support_adjustment")      # los emite el adquirente: CUDS y emisor = AccountingCustomerParty

# Documentos con numeración autorizada por la DIAN (notas y nómina llevan numeración propia de la empresa).
RANGE_KIND_OF_KIND = {"invoice": "invoice", "support_document": "support"}
RANGE_KINDS = {"invoice": "Factura electrónica", "support": "Documento soporte"}
ENV_LABELS = {"2": "habilitación", "1": "producción"}

# Qué documentos pide el set de pruebas de cada modo y en qué ajuste se configura la cantidad (0 = no se exige).
NEEDS = {
    "invoice": [("invoice", "need_invoices"), ("credit_note", "need_credit_notes"), ("debit_note", "need_debit_notes")],
    "support": [("support_document", "need_support_documents"), ("support_adjustment", "need_support_adjustments")],
    "payroll": [("payroll", "need_payrolls"), ("payroll_adjustment", "need_payroll_adjustments")],
}


def creds(settings: dict, mode: str | None) -> tuple[str, str, str]:
    """(ID, PIN, TestSetId) del software del modo. Vacío, usa el de facturación (como hace Odoo)."""
    if mode in ("support", "payroll") and settings.get(f"{mode}_software_id"):
        return (settings[f"{mode}_software_id"], settings.get(f"{mode}_software_pin", ""),
                settings.get(f"{mode}_test_set_id", ""))
    return settings.get("software_id", ""), settings.get("software_pin", ""), settings.get("test_set_id", "")


def mode_of_software(settings: dict, software_id: str) -> str | None:
    for mode in MODES:
        if software_id and creds(settings, mode)[0] == software_id:
            return mode
    return None


def needs(settings: dict, mode: str) -> list[tuple[str, int]]:
    out = []
    for kind, key in NEEDS[mode]:
        try:
            n = int(settings.get(key) or 0)
        except ValueError:
            n = 0
        if n > 0 or mode == "invoice":
            out.append((kind, n))
    return out


def is_strict(settings: dict) -> bool:
    return settings.get("strict_habilitation", "0") in ("1", "true", "on")


# ------------------------------------------------------------------------------------------- numeración
def range_errors(r: dict, habilitated=None) -> list[str]:
    """Problemas de un rango de numeración (vacío = válido). ``habilitated(kind)`` dice si el modo ya está habilitado."""
    errors = []
    kind, env = r.get("kind") or "invoice", str(r.get("environment") or "2")
    if kind not in RANGE_KINDS:
        errors.append(f"Tipo de numeración desconocido: {kind}.")
    if env not in ENV_LABELS:
        errors.append(f"Ambiente desconocido: {env}.")
    prefix = (r.get("prefix") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9]{1,4}", prefix):
        errors.append(f"El prefijo «{prefix}» debe tener de 1 a 4 letras o números.")
    try:
        lo, hi = int(r.get("from_number") or 0), int(r.get("to_number") or 0)
    except (TypeError, ValueError):
        lo = hi = 0
    if not (0 < lo < hi):
        errors.append("El rango debe cumplir 0 < desde < hasta.")
    vf, vt = r.get("valid_from") or "", r.get("valid_to") or ""
    if vf and vt and vf > vt:
        errors.append("La vigencia termina antes de empezar.")
    if env == "1":
        if not (r.get("resolution") or "").strip():
            errors.append("La numeración de producción necesita número de resolución.")
        if kind == "invoice" and not (r.get("technical_key") or "").strip():
            errors.append("La resolución de facturas necesita clave técnica.")
        if r.get("associated") and habilitated is not None and not habilitated(kind):
            errors.append(f"No se puede asociar el prefijo {prefix}: el software de {RANGE_KINDS.get(kind, kind)} no está habilitado.")
    return errors


def new_production_range(kind: str, prefix: str, from_number: int, to_number: int) -> dict:
    """Lo que entrega la DIAN al autorizar un rango de producción: resolución, vigencia y (facturas) clave técnica."""
    today = datetime.now(timezone(timedelta(hours=-5))).date()          # la DIAN fecha en hora de Colombia, no en la del servidor
    return {
        "kind": kind, "environment": "1", "associated": 0, "prefix": prefix.strip(),
        "from_number": int(from_number), "to_number": int(to_number),
        "resolution": "18760" + "".join(secrets.choice("0123456789") for _ in range(9)),
        "valid_from": today.isoformat(), "valid_to": (today + timedelta(days=730)).isoformat(),
        "technical_key": secrets.token_hex(20) if kind == "invoice" else "",
    }
