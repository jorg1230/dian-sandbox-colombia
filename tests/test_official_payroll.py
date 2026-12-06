"""Reglas oficiales de nómina electrónica (Anexo Técnico del Documento Soporte de Pago de Nómina Electrónica 1.0).

Cada campo del anexo con regla propia se prueba así: un documento COMPLETO (todos los campos del anexo, generado desde la tabla del
numeral 3) no produce hallazgos, y al quitar el campo o ponerle un valor inválido sale exactamente el código oficial con su efecto.
Los documentos que generó el módulo cx_payroll de Odoo (tests/fixtures/odoo) se prueban tal cual, sin retocar.
"""
import copy
import hashlib
import os
import re
from decimal import Decimal

import pytest
from lxml import etree

from sandbox import ubl
from sandbox.official import payroll
from sandbox.official.payroll import NOT_MONEY, _rows, _xp, not_implemented, rule_ids, rules

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "odoo")
# SoftwareID y PIN con que Odoo firmó los fixtures (el PIN se recuperó con SoftwareSC = SHA-384(SoftwareID + PIN + Numero))
SW, PIN = "1121c12b-2c83-40df-ac81-42d655bd64d3", "23001"
SETTINGS = {"payroll_software_id": SW, "payroll_software_pin": PIN, "verify_cufe": "1", "verify_signature": "1"}
EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
DS = "http://www.w3.org/2000/09/xmldsig#"
DOCS = ("NominaIndividual", "NominaIndividualDeAjuste")


def load(name):
    return etree.fromstring(open(os.path.join(FIXTURES, name), "rb").read())


def run(root, **settings):
    parsed = ubl.parse(etree.tostring(root))[0]
    return payroll.check(parsed, root, {**SETTINGS, **settings})


def codes(root, **settings):
    return [f.code for f in run(root, **settings)]


def ns_of(root):
    return {"n": etree.QName(root).namespace, "ext": EXT, "ds": DS}


def find(root, path):
    return root.xpath(_xp(path), namespaces=ns_of(root))


def set_value(root, path, value):
    """Cambia un atributo o el texto de un elemento (``value=None`` lo quita)."""
    parent_path, step = path.rsplit("/", 1)
    node = find(root, parent_path)[0]
    if step.startswith("@"):
        if value is None:
            del node.attrib[step[1:]]
        else:
            node.set(step[1:], value)
        return
    for child in node.findall(f"{{{etree.QName(root).namespace}}}{step}"):
        if value is None:
            node.remove(child)
        else:
            child.text = value


def rebase(root, **overrides):
    """Vuelve a calcular CUNE, SoftwareSC y QR de un documento alterado (para probar otras reglas con CUNE correcto)."""
    ns, name = etree.QName(root).namespace, etree.QName(root).localname
    base = root if name == "NominaIndividual" else root[1] if root[1].tag != f"{{{ns}}}TipoNota" else root[2]
    base = next((e for e in root if etree.QName(e).localname in ("Reemplazar", "Eliminar")), root)
    g = lambda p: (base.xpath(p, namespaces={"n": ns}) or [""])[0]
    deleting = etree.QName(base).localname == "Eliminar"
    vals = ["0.00"] * 3 if deleting else [g(f"n:{t}/text()") for t in ("DevengadosTotal", "DeduccionesTotal", "ComprobanteTotal")]
    cune = hashlib.sha384("".join([g("n:NumeroSecuenciaXML/@Numero"), g("n:InformacionGeneral/@FechaGen"), g("n:InformacionGeneral/@HoraGen"),
                                   *vals, g("n:Empleador/@NIT"), "0" if deleting else g("n:Trabajador/@NumeroDocumento"),
                                   g("n:InformacionGeneral/@TipoXML"), PIN, g("n:InformacionGeneral/@Ambiente")]).encode()).hexdigest()
    info = base.find(f"{{{ns}}}InformacionGeneral")
    info.set("CUNE", cune)
    prov = base.find(f"{{{ns}}}ProveedorXML")
    prov.set("SoftwareSC", hashlib.sha384((prov.get("SoftwareID") + PIN + g("n:NumeroSecuenciaXML/@Numero")).encode()).hexdigest())
    qr = {"1": "https://catalogo-vpfe.dian.gov.co", "2": "https://catalogo-vpfe-hab.dian.gov.co"}[info.get("Ambiente")]
    base.find(f"{{{ns}}}CodigoQR").text = f"{qr}/document/searchqr?documentkey={cune}"
    return root


# ------------------------------------------------------------------------------------------------ documento completo
LIST_VALUE = {"Pais": "CO", "LugarTrabajoPais": "CO", "DepartamentoEstado": "13", "LugarTrabajoDepartamentoEstado": "13",
              "MunicipioCiudad": "13001", "LugarTrabajoMunicipioCiudad": "13001", "Idioma": "es", "Ambiente": "2", "PeriodoNomina": "5",
              "TipoMoneda": "COP", "TipoTrabajador": "01", "SubTipoTrabajador": "00", "TipoDocumento": "13", "TipoContrato": "2",
              "Forma": "1", "Metodo": "1", "Tipo": "1"}
DIGITS = {"NIT": "900000001", "DV": "3", "NumeroDocumento": "1047000111", "Consecutivo": "1"}


def value_for(f, doc, variant):
    name, fmt, size = f["name"], f["fmt"], f["size"]
    parent = f["parent_path"].rsplit("/", 1)[-1]
    if name in LIST_VALUE:
        return LIST_VALUE[name]
    if name == "TipoXML":
        return payroll.XML_TYPE[doc]
    if name == "TipoNota":
        return "1" if variant == "Reemplazar" else "2"
    if name == "Version":
        return payroll.VERSION_LITERAL[doc]
    if name == "EncripCUNE":
        return "CUNE-SHA384"
    if name in ("CUNE", "CUNENov", "CUNEPred", "SoftwareSC"):
        return "a" * 96
    if name == "SoftwareID":
        return SW
    if name == "Prefijo":
        return "NE"
    if name == "Numero":
        return "NE1"
    if name == "TiempoLaborado":
        return "360"
    if name == "Porcentaje" and parent in payroll.HOUR_CODE:
        return payroll._fields()["lists"]["Porcentaje"][payroll.HOUR_CODE[parent]][1]
    if name in DIGITS:
        return DIGITS[name]
    if fmt == "B":
        return "false"
    if fmt == "F":
        return "2026-10-31"
    if fmt == "H":
        return "10:00:00-05:00" if size == "14" else "2026-10-31T10:00:00"
    if fmt == "N":
        return {"DiasTrabajados": "30", "Cantidad": "1", "Porcentaje": "4.00", "TRM": "4000.00"}.get(name, "100.00")
    return "x"


def in_variant(path, doc, variant):
    """Un documento de ajuste lleva Reemplazar o Eliminar, nunca los dos (el XSD los pone en un xs:choice)."""
    m = re.match(rf"/{doc}/(Reemplazar|Eliminar)", path)
    return not m or m.group(1) == variant


def full(doc, variant=""):
    """Documento con TODOS los campos del anexo, valores válidos y totales, CUNE, SoftwareSC y QR coherentes."""
    ns = payroll.NS_OF[doc]
    sample = load("payroll.xml" if doc == "NominaIndividual" else "payroll_adjustment.xml")
    root = etree.Element(f"{{{ns}}}{doc}", nsmap=sample.nsmap)
    root.set("SchemaLocation", "")                                   # atributo obligatorio de la raíz en el XSD, fuera de las tablas del anexo
    for f in _rows(doc).values():
        path = f["path"]
        if path == f"/{doc}" or not in_variant(path, doc, variant):
            continue
        parent_path, step = path.rsplit("/", 1)
        if step == "ext:UBLExtensions":
            root.append(copy.deepcopy(sample.find(f"{{{EXT}}}UBLExtensions")))
            continue
        parent = find(root, parent_path)[0]
        if step.startswith("@"):
            parent.set(step[1:], value_for(f, doc, variant))
        else:
            el = etree.SubElement(parent, f"{{{ns}}}{step}")
            if f["id"] and f["type"] == "E":                      # elemento con texto (los contenedores no llevan ID)
                el.text = value_for(f, doc, variant)
    base = root if not variant else root.find(f"{{{ns}}}{variant}")
    prefix = f"/{doc}" + (f"/{variant}" if variant else "")
    total = {}
    for group, key in (("Devengados", "DevengadosTotal"), ("Deducciones", "DeduccionesTotal")):
        if base.find(f"{{{ns}}}{group}") is None:
            continue
        paths = [f["path"] for f in _rows(doc).values() if f["path"].startswith(f"{prefix}/{group}/")
                 and f["fmt"] == "N" and f["name"] not in NOT_MONEY]
        total[key] = sum(Decimal(v if isinstance(v, str) else v.text) for p in paths for v in find(root, p))
        base.find(f"{{{ns}}}{key}").text = f"{total[key]:.2f}"
    if total:
        base.find(f"{{{ns}}}ComprobanteTotal").text = f"{total['DevengadosTotal'] - total['DeduccionesTotal']:.2f}"
    return rebase(root)


VARIANTS = [("NominaIndividual", ""), ("NominaIndividualDeAjuste", "Reemplazar"), ("NominaIndividualDeAjuste", "Eliminar")]


@pytest.fixture(scope="module")
def complete():
    return {(doc, variant): full(doc, variant) for doc, variant in VARIANTS}


@pytest.mark.parametrize("doc, variant", VARIANTS)
def test_complete_documents_have_no_findings(complete, doc, variant):
    assert [(f.code, f.detail) for f in run(complete[(doc, variant)])] == []


# ------------------------------------------------------------------------------------------------ regla por campo
def field_cases():
    for doc, variant in VARIANTS:
        for f in _rows(doc).values():
            if f["id"] and f["name"] != "UBLExtensions" and f["id"] not in not_implemented() and in_variant(f["path"], doc, variant):
                yield pytest.param(doc, variant, f, id=f["id"])


def seen():
    out = set()
    for doc in DOCS:
        out |= {f["id"] for f in _rows(doc).values() if f["id"] and f["name"] != "UBLExtensions"}
    return out


@pytest.mark.parametrize("doc, variant, f", list(field_cases()))
def test_each_field_rule_fires_with_its_official_code(complete, doc, variant, f):
    root = copy.deepcopy(complete[(doc, variant)])
    effect = rules()[f["id"]]["effect"]
    attempts = []
    if f["min"] >= 1:
        attempts.append(None)
    free_size = f["fmt"] == "A" and f["size"].isdigit() and not payroll._special(f)
    if f["type"] != "G" and (f["fmt"] != "A" or f["size"] or payroll._special(f)):
        attempts.append("x" * (int(f["size"]) + 1) if free_size else "ZZ")
    assert attempts, f["id"]
    for value in attempts:
        mutated = copy.deepcopy(root)
        set_value(mutated, f["path"], value)
        hits = [x for x in run(mutated) if x.code == f["id"]]
        assert hits, f"{f['id']} no se reportó con {value!r}"
        assert hits[0].severity == ("error" if effect == "R" and f["id"] not in payroll.LAW_UPDATED else "warning")
        assert hits[0].message == rules()[f["id"]]["message"]


def test_every_rule_of_the_annex_is_applied_or_listed_with_its_reason():
    applied, skipped = rule_ids(), not_implemented()
    assert applied | set(skipped) == set(rules()) and not applied & set(skipped)
    assert all(skipped.values())
    # lo que se aplica aparte de la regla por campo (el XSD y las reglas semánticas) lleva su propia prueba más abajo
    assert {"90", "92"} <= set(skipped) and {"VLR01", "NIE901", "NIAE901"} <= applied


def test_the_extracted_catalogue_is_the_annex():
    r = rules()
    assert len(r) == 440 and sum(1 for x in r.values() if x["effect"] == "R") == 411
    # mensajes tal cual, con las erratas del anexo
    assert r["NIE047"]["message"] == "Debe ir el Segundo Apellido del trabajador"
    assert r["NIE021"]["message"] == "Se debe indicar la información detallada del docuemnto según la definición establecida."
    assert r["NIE062"]["message"] == "Se debe colocar el Sueldo Base que el Trabajador tiene en la empresa".replace("Trabajador", "Trabajdor")
    assert r["NIAE022"]["message"] == 'Debe ir el literal " V1.0: Nota de Ajuste de Documento Soporte de Pago de Nómina Electrónica "'
    assert (r["NIE009"]["effect"], r["NIAE190"]["effect"], r["NIE204a"]["effect"]) == ("N", "N", "R")
    assert r["VLR01"]["message"] == "Los valores monetarios/porcentajes deben corresponder a valores Positivos"


# ------------------------------------------------------------------------------------------------ fixtures de Odoo
@pytest.mark.parametrize("name", ["payroll.xml", "payroll_adjustment.xml"])
def test_odoo_fixtures_comply_with_the_annex(name):
    assert [(f.code, f.detail) for f in run(load(name))] == []


def test_odoo_fixtures_are_rejected_when_their_pin_is_not_the_one_configured():
    # el CUNE y el SoftwareSC dependen del PIN: con otro PIN el documento no corresponde al software
    assert set(codes(load("payroll.xml"), payroll_software_pin="99999")) == {"NIE024", "NIE020"}
    assert set(codes(load("payroll_adjustment.xml"), payroll_software_pin="99999")) == {"NIAE024", "NIAE020"}
    assert codes(load("payroll.xml"), payroll_software_id="otro-software") == ["NIE019"]


@pytest.mark.parametrize("tag, annex, odoo_2026", [("HED", "25.00", "25.00"), ("HEN", "75.00", "75.00"), ("HRN", "35.00", "35.00"),
                                                  ("HEDDF", "100.00", "115.00"), ("HRDDF", "75.00", "90.00"),
                                                  ("HENDF", "150.00", "165.00"), ("HRNDF", "110.00", "125.00")])
def test_hour_percentages_must_be_those_of_table_5_5_5(complete, tag, annex, odoo_2026):
    """Hallazgo sobre cx_payroll: con la ley de 2026 (recargo dominical 90 %) Odoo calcula 115/90/165/125 y la tabla 5.5.5 del anexo v1.0
    (de 2021) solo admite 100/75/150/110 en los dominicales y festivos. Sin evidencia de que la DIAN real lo acepte, la regla es la del anexo."""
    path = f"/NominaIndividual/Devengados/{tag}s/{tag}/@Porcentaje"
    rid = _rows("NominaIndividual")[path]["id"]
    root = copy.deepcopy(complete[("NominaIndividual", "")])
    set_value(root, path, annex)
    assert rid not in codes(root)
    set_value(root, path, odoo_2026)
    assert (rid in codes(root)) == (odoo_2026 != annex)
    set_value(root, path, "-" + annex)
    assert rid in codes(root) or "VLR01" in codes(root)


def test_empty_required_text_attribute_is_not_rejected():
    """cx_payroll emite SegundoApellido="" cuando el trabajador no tiene segundo apellido. El anexo (NIE047) dice «Debe ir», no dice que
    vacío sea inválido, y el XSD lo admite: sin evidencia de la DIAN real no se rechaza (la ausencia del atributo sí: ZB01 y NIE047)."""
    root = individual()
    assert root.find(".//{*}Trabajador").get("SegundoApellido") == "" and codes(root) == []


# ------------------------------------------------------------------------------------------------ semánticas, una por una
def individual():
    return load("payroll.xml")


def adjust():
    return load("payroll_adjustment.xml")


def test_totals_must_add_up_with_a_tolerance_of_two_pesos():
    root = individual()
    set_value(root, "/NominaIndividual/DevengadosTotal", "3249097.00")                  # +2.00: dentro de la tolerancia
    set_value(root, "/NominaIndividual/ComprobanteTotal", "3009097.00")
    assert codes(rebase(root)) == []
    set_value(root, "/NominaIndividual/DevengadosTotal", "3249098.00")                  # +3.00: fuera
    set_value(root, "/NominaIndividual/ComprobanteTotal", "3009098.00")
    assert codes(rebase(root)) == ["NIE187"]
    root = individual()
    set_value(root, "/NominaIndividual/DeduccionesTotal", "240003.00")
    set_value(root, "/NominaIndividual/ComprobanteTotal", "3009092.00")
    assert codes(rebase(root)) == ["NIE188"]
    root = individual()
    set_value(root, "/NominaIndividual/ComprobanteTotal", "3000000.00")
    assert codes(rebase(root)) == ["NIE189"]
    root = adjust()
    set_value(root, "/NominaIndividualDeAjuste/Reemplazar/DevengadosTotal", "1.00")
    assert "NIAE187" in codes(rebase(root))


def test_redondeo_reports_the_difference_between_totals_and_parts():
    root = individual()
    set_value(root, "/NominaIndividual/DevengadosTotal", "3249100.00")                  # +5.00
    set_value(root, "/NominaIndividual/ComprobanteTotal", "3009100.00")
    assert codes(rebase(root)) == ["NIE187"]
    redondeo = etree.Element(f"{{{etree.QName(root).namespace}}}Redondeo")
    redondeo.text = "5.00"
    root.find(f"{{{etree.QName(root).namespace}}}DevengadosTotal").addprevious(redondeo)
    assert codes(rebase(root)) == []


def test_cune_and_security_code_follow_the_annex_formula():
    root = individual()
    set_value(root, "/NominaIndividual/NumeroSecuenciaXML/@Consecutivo", "1589096")
    set_value(root, "/NominaIndividual/NumeroSecuenciaXML/@Numero", "NE1589096")           # otro número: el CUNE y el SoftwareSC cambian
    assert set(codes(root)) == {"NIE024", "NIE020", "NIE021"} or set(codes(root)) == {"NIE024", "NIE020"}
    assert codes(rebase(root)) == []
    root = individual()
    set_value(root, "/NominaIndividual/InformacionGeneral/@CUNE", "0" * 96)
    assert "NIE024" in codes(root)
    root = individual()
    set_value(root, "/NominaIndividual/InformacionGeneral/@HoraGen", "15:29:55-05:00")        # un segundo distinto cambia el CUNE
    assert codes(root) == ["NIE024"]
    assert codes(root, verify_cufe="0") == []                                             # sin verificación de CUNE: solo el formato
    assert codes(root, payroll_software_pin="") == []                                     # sin PIN configurado no se puede calcular


def test_cune_of_a_deletion_uses_zeros_and_worker_zero():
    root = full("NominaIndividualDeAjuste", "Eliminar")
    assert codes(root) == []
    set_value(root, "/NominaIndividualDeAjuste/Eliminar/InformacionGeneral/@CUNE", "b" * 96)
    assert codes(root) == ["NIAE234", "NIAE238"]                                          # el QR lleva el CUNE


@pytest.mark.parametrize("env, url", [("2", "https://catalogo-vpfe.dian.gov.co/document/searchqr?documentkey="),
                                      ("1", "https://catalogo-vpfe-hab.dian.gov.co/document/searchqr?documentkey=")])
def test_qr_url_depends_on_the_environment(env, url):
    root = individual()
    set_value(root, "/NominaIndividual/InformacionGeneral/@Ambiente", env)
    root = rebase(root)
    set_value(root, "/NominaIndividual/CodigoQR", url + root.xpath("string(//*[local-name()='InformacionGeneral']/@CUNE)"))
    assert codes(root, verify_cufe="0") == ["NIE021"]


@pytest.mark.parametrize("name, code", [("payroll.xml", "NIE901"), ("payroll_adjustment.xml", "NIAE901")])
def test_namespaces_must_be_declared_in_the_header(name, code):
    raw = open(os.path.join(FIXTURES, name), "rb").read()
    assert codes(etree.fromstring(raw)) == []
    wrong = raw.replace(b'xmlns="dian:gov:co:facturaelectronica:', b'xmlns="dian:gov:co:otro:')
    assert code in codes(etree.fromstring(wrong))
    # declarado en un elemento interno y no en la cabecera
    inline = raw.replace(b' xmlns:ds="http://www.w3.org/2000/09/xmldsig#"', b"", 1).replace(
        b"<ds:Signature ", b'<ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#" ', 1)
    assert code in codes(etree.fromstring(inline))


def test_signature_group_is_required_once_unless_verification_is_off():
    root = individual()
    ext = find(root, "/NominaIndividual/ext:UBLExtensions")[0]
    ext.getparent().remove(ext)
    assert "NIE001" in codes(root)
    assert "NIE001" not in codes(root, verify_signature="0")
    root = individual()
    for sig in root.iter(f"{{{DS}}}Signature"):
        sig.getparent().remove(sig)
    assert "NIE001" in codes(root)


def test_xsd_failure_is_zb01_and_the_rule_of_the_field_is_reported_too():
    root = individual()
    set_value(root, "/NominaIndividual/Trabajador/@SegundoApellido", None)             # el XSD lo exige y el anexo también (NIE047)
    found = run(root)
    assert [f.code for f in found] == ["ZB01", "NIE047"]
    assert found[0].message == "Fallo en el esquema XML del archivo"
    root = individual()
    periodo, numero = find(root, "/NominaIndividual/Periodo")[0], find(root, "/NominaIndividual/NumeroSecuenciaXML")[0]
    periodo.addprevious(numero)                                                         # fuera del orden del xs:sequence
    assert codes(root) == ["ZB01"]


def test_note_type_must_match_replace_or_delete():
    root = adjust()
    set_value(root, "/NominaIndividualDeAjuste/TipoNota", "2")
    assert "NIAE214" in codes(root)
    set_value(root, "/NominaIndividualDeAjuste/TipoNota", "3")
    assert "NIAE214" in codes(root)
    set_value(root, "/NominaIndividualDeAjuste/TipoNota", "1")
    assert codes(root) == []


def test_xml_type_is_102_for_payroll_and_103_for_adjustments():
    root = individual()
    set_value(root, "/NominaIndividual/InformacionGeneral/@TipoXML", "103")
    assert "NIE202" in codes(root)
    root = adjust()
    set_value(root, "/NominaIndividualDeAjuste/Reemplazar/InformacionGeneral/@TipoXML", "102")
    assert "NIAE202" in codes(root)


def test_number_is_prefix_plus_consecutive_without_spaces_or_hyphens():
    for value in ("NE-1589095", "NE 1589095", "1589095", "NE1589096"):
        root = individual()
        set_value(root, "/NominaIndividual/NumeroSecuenciaXML/@Numero", value)
        assert "NIE012" in codes(root, verify_cufe="0"), value


def test_worked_time_is_a_number_of_at_least_one():
    for value in ("0", "abc", "-5", ""):
        root = individual()
        set_value(root, "/NominaIndividual/Periodo/@TiempoLaborado", value)
        assert "NIE006" in codes(root), value
    root = individual()
    set_value(root, "/NominaIndividual/Periodo/@TiempoLaborado", "1908.00")               # el ejemplo del numeral 8.3.1
    assert codes(root) == []


def test_language_must_be_spanish_for_colombia():
    root = individual()
    set_value(root, "/NominaIndividual/LugarGeneracionXML/@Idioma", "en")
    assert "NIE016" in codes(root)
    set_value(root, "/NominaIndividual/LugarGeneracionXML/@Pais", "US")                    # fuera de Colombia basta con un código ISO 639-1
    assert "NIE016" not in codes(root)


def test_values_must_be_positive_vlr01():
    root = individual()
    set_value(root, "/NominaIndividual/Devengados/Basico/@SueldoTrabajado", "-3000000.00")
    found = [f for f in run(root) if f.code == "VLR01"]
    assert found and found[0].message == "Los valores monetarios/porcentajes deben corresponder a valores Positivos"
    assert found[0].severity == "error"
    root = individual()
    set_value(root, "/NominaIndividual/Deducciones/Salud/@Porcentaje", "-4.00")
    assert "VLR01" in codes(root)


def test_formats_dates_booleans_times_numbers_and_lists():
    cases = [("/NominaIndividual/Periodo/@FechaIngreso", "2025-02-30", "NIE002"),
             ("/NominaIndividual/Periodo/@FechaIngreso", "01/01/2025", "NIE002"),
             ("/NominaIndividual/Trabajador/@AltoRiesgoPension", "True", "NIE043"),
             ("/NominaIndividual/Trabajador/@SalarioIntegral", "1", "NIE056"),
             ("/NominaIndividual/InformacionGeneral/@HoraGen", "25:00:00-05:00", "NIE027"),
             ("/NominaIndividual/InformacionGeneral/@HoraGen", "15:29:54", "NIE027"),
             ("/NominaIndividual/Trabajador/@Sueldo", "3.000.000,00", "NIE062"),
             ("/NominaIndividual/Trabajador/@Sueldo", "", "NIE062"),
             ("/NominaIndividual/Devengados/Basico/@DiasTrabajados", "100", "NIE069"),       # tamaño 1-2
             ("/NominaIndividual/Empleador/@NIT", "900.000.001", "NIE033"),
             ("/NominaIndividual/Empleador/@DV", "123", "NIE034"),
             ("/NominaIndividual/Trabajador/@NumeroDocumento", "1047-000111", "NIE045"),
             ("/NominaIndividual/Trabajador/@TipoDocumento", "99", "NIE044"),
             ("/NominaIndividual/Trabajador/@TipoContrato", "9", "NIE061"),
             ("/NominaIndividual/LugarGeneracionXML/@MunicipioCiudad", "99999", "NIE015"),
             ("/NominaIndividual/InformacionGeneral/@TipoMoneda", "ZZZ", "NIE030"),
             ("/NominaIndividual/InformacionGeneral/@PeriodoNomina", "7", "NIE029"),
             ("/NominaIndividual/InformacionGeneral/@Version", "V1.0: Nómina", "NIE022"),
             ("/NominaIndividual/InformacionGeneral/@EncripCUNE", "CUNE-SHA256", "NIE025"),
             ("/NominaIndividual/Pago/@Metodo", "1000", "NIE065"),
             ("/NominaIndividual/FechasPagos/FechaPago", "2026-10-32", "NIE203"),
             ("/NominaIndividual/Deducciones/FondoPension/@Porcentaje", "4", "NIE164")]       # tamaño 4-6
    for path, value, code in cases:
        root = individual()
        set_value(root, path, value)
        assert code in codes(root, verify_cufe="0"), (path, value)


def test_optional_fields_with_a_notification_effect_are_warnings_not_rejections():
    root = adjust()
    set_value(root, "/NominaIndividualDeAjuste/Reemplazar/ReemplazandoPredecesor/@NumeroPred", None)
    set_value(root, "/NominaIndividualDeAjuste/Reemplazar/ReemplazandoPredecesor/@FechaGenPred", "no-es-fecha")
    found = {f.code: f.severity for f in run(root)}
    assert found["NIAE190"] == found["NIAE192"] == "warning" and found["ZB01"] == "error"


def test_other_root_elements_are_not_payroll():
    assert payroll.check(None, etree.fromstring(b"<Invoice/>"), SETTINGS) == []


def test_sunday_surcharge_percentages_of_the_2025_law_are_a_notification_not_a_rejection():
    """El anexo v1.0 (2021) pide 100/75/150/110; Odoo emite 115/90/165/125 (Ley 2466 de 2025, desde 2026-07-01). La prueba parametrizada de
    arriba comprueba que saltan con su código y como «warning»; aquí queda fijado cuáles son y que no pasan a rechazo sin querer."""
    assert payroll.LAW_UPDATED == {"NIE092", "NIE097", "NIE102", "NIE107", "NIAE092", "NIAE097", "NIAE102", "NIAE107"}
    assert all(rules()[i]["effect"] == "R" for i in payroll.LAW_UPDATED)       # en el anexo siguen siendo rechazo
