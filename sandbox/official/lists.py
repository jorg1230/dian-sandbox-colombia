"""Reglas «el valor debe estar en la lista» y reglas hermanas de la factura y las notas (anexo 1.9, numeral 13).

Las listas salen de la caja de herramientas de la DIAN (``toolbox.json``, generado por ``tools/extract_toolbox.py``). Se registran en
``invoice`` como las demás reglas: cada base (``AJ26``) se expande a ``F``/``C``/``D`` solo si existe en ``rules.json``.
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache

from . import HERE
from .invoice import PARTIAL, impl


@lru_cache(maxsize=1)
def tables() -> dict[str, dict[str, list[str]]]:
    data = json.loads((HERE / "toolbox.json").read_text(encoding="utf-8"))
    data["tributos"]["06"].append("ReteFuente")          # así lo llama la tabla de tarifas (13.3.11) y lo envían los programas
    return data


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.casefold())


def _val(node) -> str:
    return (node if isinstance(node, str) else node.text or "").strip()


# -------------------------------------------------------------------------------------------- código en lista
S = "cac:AccountingSupplierParty"
C = "cac:AccountingCustomerParty"
DA = "cac:Delivery/cac:DeliveryAddress"
DP = "cac:Delivery/cac:DeliveryParty"
TAXES = ("cac:TaxTotal", "cac:WithholdingTaxTotal", "{L}/cac:TaxTotal", "{L}/cac:WithholdingTaxTotal")


#: base -> (ruta, valor inválido, código que debe acompañarlo) de las reglas declarativas; las pruebas recorren este registro
REGISTRY: dict[str, tuple[str, str, tuple | None]] = {}


def listed(base: str, path: str, *names: str, split: bool = False) -> None:
    """Cada valor de ``path`` (con contenido) está en alguna de las listas ``names``. ``split``: varios valores separados por «;»."""
    REGISTRY[base] = (path, "ZZZQ", None)

    @impl(base)
    def _check(c, path=path):
        allowed = set().union(*(tables()[n] for n in names))
        for node in c.xp(path):
            value = _val(node)
            for item in (value.split(";") if split else [value]):
                if value and item.strip() not in allowed:
                    c.emit(base, f"{item.strip()!r}")
                    return


def named(base: str, parent: str, code: str, name: str, table: str) -> None:
    """El nombre corresponde al código informado a su lado (sin distinguir tildes, mayúsculas ni puntuación)."""
    REGISTRY[base] = (parent + "/" + name, "ZZZQ", (parent + "/" + code, next(iter(tables()[table]))))

    @impl(base)
    def _check(c):
        for node in c.xp(parent):
            key, got = c.t(code, node), c.t(name, node)
            valid = tables()[table].get(key) if key != "ZZ" else None
            # se admite el nombre corto o el largo («Cartagena» / «Cartagena de Indias», «Bogotá» / «Bogotá, D.C.»)
            if got and valid and not any(_norm(v).startswith(_norm(got)) or _norm(got).startswith(_norm(v)) for v in valid if v):
                c.emit(base, f"{got!r} no corresponde al código {key}")
                return


def address(path: str, ids: dict[str, str]) -> None:
    """Municipio, departamento, país y código postal de una dirección. Los códigos DANE solo se exigen si el país es Colombia."""
    colombian = path + "[cac:Country/cbc:IdentificationCode='CO']"
    if "city" in ids:
        listed(ids["city"], colombian + "/cbc:ID", "municipios")
        named(ids["city_name"], colombian, "cbc:ID", "cbc:CityName", "municipios")
        named(ids["dept_name"], colombian, "cbc:CountrySubentityCode", "cbc:CountrySubentity", "departamentos")
        listed(ids["dept"], colombian + "/cbc:CountrySubentityCode", "departamentos")
    if "country" in ids:
        listed(ids["country"], path + "/cac:Country/cbc:IdentificationCode", "paises")
        named(ids["country_name"], path + "/cac:Country", "cbc:IdentificationCode", "cbc:Name", "paises")
    if "postal" in ids:
        listed(ids["postal"], colombian + "/cbc:PostalZone", "postales")


def _ids(prefix: str, **numbers: int) -> dict[str, str]:
    return {k: f"{prefix}{n:02d}" for k, n in numbers.items()}


address(S + "/cac:Party/cac:PhysicalLocation/cac:Address", _ids("AJ", city=9, city_name=10, dept_name=11, dept=12, postal=73))
address(S + "/cac:Party/cac:PartyTaxScheme/cac:RegistrationAddress", _ids("AJ", city=29, city_name=30, dept_name=31, dept=32, postal=74))
address(C + "/cac:Party/cac:PhysicalLocation/cac:Address",
        _ids("AK", city=9, city_name=10, dept_name=11, dept=12, country=16, country_name=17, postal=57))
address(C + "/cac:Party/cac:PartyTaxScheme/cac:RegistrationAddress",
        _ids("AK", city=29, city_name=30, dept_name=31, dept=32, country=36, country_name=37, postal=58))
address(DA, _ids("AM", city=5, city_name=6, dept_name=7, dept=8, country=12, country_name=13, postal=68))
address(DP + "/cac:PhysicalLocation/cac:Address",
        _ids("AM", city=20, city_name=21, dept_name=22, dept=23, country=27, country_name=28, postal=69))
address(DP + "/cac:PartyTaxScheme/cac:RegistrationAddress",
        _ids("AM", city=40, city_name=41, dept_name=42, dept=43, country=47, country_name=48, postal=70))

# responsabilidades fiscales y tributo del responsable
HOLDER = S + "/cac:Party/cac:PartyLegalEntity/cac:ShareholderParty/cac:Party/cac:PartyTaxScheme"
for _level, _scheme_id, _scheme_name, _party in (
        ("AJ26", "AJ40", "AJ41", S + "/cac:Party/cac:PartyTaxScheme"), ("AK26", "AK40", "AK41", C + "/cac:Party/cac:PartyTaxScheme"),
        ("AM37", "AM51", "AM52", DP + "/cac:PartyTaxScheme"), ("AJ62", "AJ65", "AJ66", HOLDER)):
    listed(_level, _party + "/cbc:TaxLevelCode", "responsabilidades", split=True)
    listed(_scheme_id, _party + "/cac:TaxScheme/cbc:ID", "tributo_adquiriente")
    named(_scheme_name, _party + "/cac:TaxScheme", "cbc:ID", "cbc:Name", "tributo_adquiriente")

# tipos de documento de identidad y de sujeto
listed("AJ02b", S + "/cbc:AdditionalAccountID", "organizacion")
listed("AK48", C + "/cac:Party/cac:PartyLegalEntity/cbc:CompanyID/@schemeName", "tipo_id")
listed("AK63", C + "/cac:Party/cac:PartyIdentification/cbc:ID/@schemeName", "tipo_id")
listed("AL06", "cac:TaxRepresentativeParty/cac:PartyIdentification/cbc:ID/@schemeName", "tipo_id")
listed("AM36", DP + "/cac:PartyTaxScheme/cbc:CompanyID/@schemeName", "tipo_id")
listed("AM59", DP + "/cac:PartyLegalEntity/cbc:CompanyID/@schemeName", "tipo_id")
listed("BA08", "{L}/cac:Item/cac:InformationContentProviderParty/cac:PowerOfAttorney/cac:AgentParty/cac:PartyIdentification"
               "/cbc:ID/@schemeName", "tipo_id")


@impl("AJ61")
def _shareholder_scheme(c):
    if any(_val(n) != "31" for n in c.xp(HOLDER + "/cbc:CompanyID/@schemeName")):
        c.emit("AJ61")


# pago, unidades, entrega, precio de referencia, conceptos de nota
listed("AN02", "cac:PaymentMeans/cbc:ID", "formas_pago")
listed("AN03", "cac:PaymentMeans/cbc:PaymentMeansCode", "medios_pago")
listed("AV05", "{L}/{Q}/@unitCode", "unidades")
listed("BB05", "{L}/cac:Price/cbc:BaseQuantity/@unitCode", "unidades")
listed("AX10", "{L}/cac:TaxTotal/cac:TaxSubtotal/cbc:BaseUnitMeasure/@unitCode", "unidades")
listed("BF05", "{L}/cac:Item/cac:AdditionalItemProperty/cbc:ValueQuantity/@unitCode", "unidades")
listed("BC04", "cac:DeliveryTerms/cbc:LossRiskResponsibilityCode", "incoterms")
listed("AW05", "{L}/cac:PricingReference/cac:AlternativeConditionPrice/cbc:PriceTypeCode", "precio_referencia")
listed("BF03@CD", "cac:DiscrepancyResponse[parent::*[local-name()='CreditNote']]/cbc:ResponseCode", "concepto_nc")
listed("BF03@CD", "cac:DiscrepancyResponse[parent::*[local-name()='DebitNote']]/cbc:ResponseCode", "concepto_nd")
PARTIAL.pop("BF03@CD", None)


@impl("AD02")
def _operation_type(c):
    value = c.t("cbc:CustomizationID")
    allowed = set(tables()["operacion_" + c.pre])
    if c.pre == "F":
        allowed |= set(tables()["operacion_salud"])
    if value not in allowed:
        c.emit("AD02", f"{value!r}")


# -------------------------------------------------------------------------------------------- tributos y tarifas
for _id, _name, _pct, _path in zip(("AS16", "AT12", "AX16", "AY12"), ("AS17", "AT13", "AX17", "AY13"),
                                   ("AS14", "AT10", "AX14", "AY10"), TAXES):
    _category = _path + "/cac:TaxSubtotal/cac:TaxCategory"
    listed(_id, _category + "/cac:TaxScheme/cbc:ID", "tributos")
    named(_name, _category + "/cac:TaxScheme", "cbc:ID", "cbc:Name", "tributos")

#: tarifas de la tabla 13.3.11 que se comprueban (IVA, INC, ReteIVA y ReteRenta; ReteICA y los nominales son libres o cambian cada año)
RATES = {"01": {0, 5, 16, 19}, "04": {0, 2, 4, 8, 16}, "05": {15, 100},
         "06": {0.1, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 6, 7, 10, 11, 20}}


def _rates(base: str, path: str) -> None:
    @impl(base)
    def _check(c):
        for cat in c.xp(path + "/cac:TaxSubtotal/cac:TaxCategory"):
            scheme, pct = c.t("cac:TaxScheme/cbc:ID", cat), c.num("cbc:Percent", cat)
            if scheme in RATES and pct is not None and float(pct) not in RATES[scheme]:
                c.emit(base, f"tributo {scheme}: {pct}")
                return
    PARTIAL[base] = "solo IVA, INC, ReteIVA y ReteRenta; las demás tarifas son nominales o cambian cada año"


for _base, _path in zip(("AS14", "AT10", "AX14", "AY10"), TAXES):
    _rates(_base, _path)


@impl("AZ11", "AZ12")
def _product_standard(c):
    names = {"001": "UNSPSC", "010": "GTIN"}
    for node in c.xp("{L}/cac:Item/cac:StandardItemIdentification/cbc:ID"):
        scheme = node.get("schemeID", "")
        if scheme and scheme not in ("001", "010", "020", "999"):
            c.emit("AZ11", f"schemeID {scheme!r}")
        elif scheme in names and node.get("schemeName") not in (None, names[scheme]):
            c.emit("AZ12", f"schemeName {node.get('schemeName')!r} con schemeID {scheme}")


@impl("AS09", "AS11")
def _nominal_tax(c):
    for sub in c.xp("cac:TaxTotal/cac:TaxSubtotal"):
        per_unit = c.xp("cac:TaxCategory/cbc:PerUnitAmount|cbc:PerUnitAmount", sub)
        measure = c.xp("cbc:BaseUnitMeasure|cac:TaxCategory/cbc:BaseUnitMeasure", sub)
        if per_unit and not measure:
            c.emit("AS09")
        if measure and not per_unit:
            c.emit("AS11")


@impl("AM26", "AM46")
def _delivery_country(c):
    for base, path in (("AM26", DP + "/cac:PhysicalLocation/cac:Address"), ("AM46", DP + "/cac:PartyTaxScheme/cac:RegistrationAddress")):
        if any(not c.xp("cac:Country", a) for a in c.xp(path)):
            c.emit(base)


# -------------------------------------------------------------------------------------------- moneda de cada importe (remiten a FAD15b)
TOTALS = "{T}/cbc:"
SUB = "/cac:TaxSubtotal/cbc:"
AMOUNTS = {
    "AQ08": "cac:AllowanceCharge/cbc:Amount", "AQ10": "cac:AllowanceCharge/cbc:BaseAmount",
    "AS12": TAXES[0] + SUB + "PerUnitAmount", "AX12": TAXES[2] + SUB + "PerUnitAmount", "AX19": "cac:TaxTotal/cbc:RoundingAmount",
    "AU03": TOTALS + "LineExtensionAmount", "AU05": TOTALS + "TaxExclusiveAmount", "AU07": TOTALS + "TaxInclusiveAmount",
    "AU09": TOTALS + "AllowanceTotalAmount", "AU11": TOTALS + "ChargeTotalAmount", "AU13": TOTALS + "PrepaidAmount",
    "AU15": TOTALS + "PayableAmount", "AV07": "{L}/cbc:LineExtensionAmount",
    "AW04": "{L}/cac:PricingReference/cac:AlternativeConditionPrice/cbc:PriceAmount", "BB03": "{L}/cac:Price/cbc:PriceAmount",
    "BD04@F": "cac:PrepaidPayment/cbc:PaidAmount", "BE07": "{L}/cac:AllowanceCharge/cbc:Amount",
    "BE09": "{L}/cac:AllowanceCharge/cbc:BaseAmount",
}
for _head, _sub_id, _tax_id, _path in zip(("AS03", "AT03", "AX03", "AY03"), ("AS06", "AT06", "AX06", "AY06"),
                                          ("AS08", "AT08", "AX08", "AY08"), TAXES):
    AMOUNTS.update({_head: _path + "/cbc:TaxAmount", _sub_id: _path + SUB + "TaxableAmount", _tax_id: _path + SUB + "TaxAmount"})


def _currency(base: str, path: str) -> None:
    REGISTRY[base] = (path + "/@currencyID", "USD", None)

    @impl(base)
    def _check(c):
        code = c.t("cbc:DocumentCurrencyCode")
        if code and any(_val(n) != code for n in c.xp(path + "/@currencyID")):
            c.emit(base, f"{path}: la moneda no es {code}")


for _base, _path in AMOUNTS.items():
    _currency(_base, _path)
listed("AD15a", "cbc:DocumentCurrencyCode", "moneda")
PARTIAL.pop("AD15a", None)


@impl("AW03")
def _reference_price(c):
    for ref in c.xp("{L}/cac:PricingReference"):
        if not (c.num("cac:AlternativeConditionPrice/cbc:PriceAmount", ref) or 0) > 0:
            c.emit("AW03")
