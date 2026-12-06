"""Reglas oficiales de validación de la DIAN (Anexo Técnico de Factura Electrónica de Venta, versión 1.9).

Los datos de ``fields.json`` y ``rules.json`` salen del PDF oficial con ``tools/extract_annex.py``; los de conexión,
certificado y firma (serie ``Z``) están transcritos del numeral 8.8. Cada hallazgo lleva el código y el mensaje oficial,
y se informa igual que la DIAN: ``Regla: FAD06, Rechazo: Valor del CUFE no está calculado correctamente``.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent

#: Serie Z (numeral 8.8 del anexo): conexión, esquema XML, certificados y firma. código -> (efecto, mensaje).
TRANSPORT_RULES: dict[str, tuple[str, str]] = {
    "ZA01": ("R", "Tamaño del mensaje superior al límite establecido [Máximo: 500 KB]"),
    "ZB01": ("R", "Fallo en el esquema XML del archivo"),
    "ZB02": ("R", "No es permitida la presencia de caracteres de edición en el inicio/fin o entre los tags del mensaje"),
    "ZB03": ("R", "XML con codificación diferente de UTF-8"),
    "ZB04": ("R", "XML no cumple con las personalizaciones de UBL-DIAN"),
    "ZC01": ("R", "Certificado de la Transmisión vencido"),
    "ZC02": ("R", "Certificado de Transmisión – Error en el acceso a la CRL"),
    "ZC03": ("R", "Certificado de Transmisión revocado"),
    "ZC04": ("R", "Certificado de Transmisión – Error en la Cadena de Certificación"),
    "ZC05": ("R", "La cadena de confianza No se pudo verificar o se encuentra revocada."),
    "ZC06": ("R", "El certificado no contiene los atributos para realizar conexión de trasmisión."),
    "ZD01": ("R", "Certificado de Firma inexistente en el archivo"),
    "ZD02": ("R", "Certificado de la Firma con data de validez inválida"),
    "ZD03": ("R", "Certificado de la Firma – Error en el acceso a la CRL"),
    "ZD04": ("R", "Certificado de la Firma revocado"),
    "ZD05": ("R", "Cadena de confianza del certificado digital es incorrecta, certificado no fue emitido por una ECD avalada por la ONAC."),
    "ZD06": ("R", "La cadena de confianza no se puede verificar o se encuentra revocada."),
    "ZD07": ("R", "El certificado no contiene los atributos para realizar la firma digital con no repudio."),
    "ZE01": ("R", "Certificado de la Firma con estándar inválido"),
    "ZE02": ("R", "Valor de la Firma inválido"),
    "ZE03": ("R", "ID del emisor difiere del propietario del Certificado Digital"),
}


@lru_cache(maxsize=1)
def rules() -> dict[str, dict]:
    return json.loads((HERE / "rules.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def fields() -> list[dict]:
    return json.loads((HERE / "fields.json").read_text(encoding="utf-8"))


def effect(rule_id: str) -> str:
    if rule_id in TRANSPORT_RULES:
        return TRANSPORT_RULES[rule_id][0]
    return (rules().get(rule_id) or {}).get("effect", "R")


def message(rule_id: str) -> str:
    if rule_id in TRANSPORT_RULES:
        return TRANSPORT_RULES[rule_id][1]
    return (rules().get(rule_id) or {}).get("message", "")


def finding(rule_id: str, detail: str = ""):
    """``Finding`` con el código y el mensaje oficiales. ``detail`` solo ayuda a quien depura: no viaja en la respuesta."""
    from ..ubl import Finding
    return Finding(rule_id, message(rule_id), "error" if effect(rule_id) == "R" else "warning", detail)


def make(code: str, effect: str, message: str, detail: str = ""):
    """``Finding`` para reglas de otros anexos (nómina, documento soporte) con su código y mensaje oficiales. ``effect``: ``R`` o ``N``."""
    from ..ubl import Finding
    return Finding(code, message, "error" if effect == "R" else "warning", detail)
