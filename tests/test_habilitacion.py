"""Habilitación estricta: software por modo, set de pruebas, estado, producción y numeración autorizada."""
import sqlite3
from datetime import date

import pytest
from lxml import etree

from sandbox import habilitacion as hab
from sandbox import ubl
from sandbox.store import Store
from tests.conftest import META, TEST_SET, sample, soap, zip_b64

NS = ubl.NS
PAYROLL = {"software_id": "11111111-1111-4111-8111-111111111111", "software_pin": "54321",
           "test_set_id": "11111111-1111-4111-8111-1111111111aa"}
HAB_OK = "2026-01-01T00:00:00+00:00"
NO_CRYPTO = {"verify_signature": "0", "verify_cufe": "0"}      # los documentos se alteran a mano: ya no coincide firma ni CUFE


def call(client, op, env="2", **fields):
    path = "/prod/WcfDianCustomerServices.svc" if env == "1" else "/WcfDianCustomerServices.svc"
    r = client.post(path, data=soap(op, **fields), headers={"Content-Type": "application/soap+xml"})
    return r, etree.fromstring(r.data)


def text(node, name):
    return " | ".join(t for n in node.xpath(f".//*[local-name()='{name}']") for t in n.itertext())


def zip_key(root):
    return root.xpath("//*[local-name()='ZipKey']")[0].text or ""


def result(client, key):
    _, root = call(client, "GetStatusZip", trackId=key)
    return root.xpath("//*[local-name()='DianResponse']")[0]


def retarget(xml, number=None, env=None, software=None):
    """Cambia número, ambiente o software de un documento de muestra y recalcula el código de seguridad."""
    root = etree.fromstring(xml)
    top = root.xpath("//cbc:ID", namespaces=NS)[0]
    if number:
        top.text = number
    if env:
        root.xpath("//cbc:ProfileExecutionID", namespaces=NS)[0].text = env
    if env == "1":                                   # la resolución de producción rige desde hoy
        root.xpath("//cbc:IssueDate", namespaces=NS)[0].text = date.today().isoformat()
    sid, pin = software or (META["software_id"], META["pin"])
    for sw in root.xpath("//*[local-name()='SoftwareID']"):
        sw.text = sid
    for sc in root.xpath("//*[local-name()='SoftwareSecurityCode']"):
        sc.text = ubl.software_security_code(sid, pin, top.text)
    return etree.tostring(root)


def send_bill(client, xml, env="2", name="doc.xml"):
    _, root = call(client, "SendBillSync", env=env, fileName="d.zip", contentFile=zip_b64(name, xml))
    return text(root, "StatusCode"), text(root, "ErrorMessage")


def payroll_with(software):
    """Nómina de muestra firmada por otro software (ID y SoftwareSC del modo de nómina)."""
    name, xml = sample("payroll")
    root = etree.fromstring(xml)
    prov = root.xpath("//*[local-name()='ProveedorXML']")[0]
    number = root.xpath("//*[local-name()='NumeroSecuenciaXML']")[0].get("Numero")
    prov.set("SoftwareID", software["software_id"])
    prov.set("SoftwareSC", ubl.software_security_code(software["software_id"], software["software_pin"], number))
    return name, etree.tostring(root)


@pytest.fixture()
def strict(store):
    store.set_settings({"strict_habilitation": "1"})
    return store


def habilitate_invoice(store):
    store.set_settings({"hab_invoice": HAB_OK})


# ------------------------------------------------------------------------------ software y set por modo
def test_payroll_has_its_own_software_and_test_set_id(client, store):
    store.set_settings({"hab_invoice": HAB_OK, "payroll_software_id": PAYROLL["software_id"],
                        "payroll_software_pin": PAYROLL["software_pin"], "payroll_test_set_id": PAYROLL["test_set_id"]})
    name, xml = sample("payroll")
    # con el TestSetId de facturación el simulador responde que no es el de nómina
    _, root = call(client, "SendTestSetAsync", fileName="n.zip", contentFile=zip_b64(name, xml), testSetId=TEST_SET)
    assert not zip_key(root) and "Nómina electrónica" in text(root, "ErrorMessage")
    # con el suyo recibe el documento, pero este viene firmado con el software de facturación
    _, root = call(client, "SendTestSetAsync", fileName="n.zip", contentFile=zip_b64(name, xml),
                   testSetId=PAYROLL["test_set_id"])
    resp = result(client, zip_key(root))
    assert text(resp, "StatusCode") == "99" and "SBX-SW-001" in text(resp, "ErrorMessage")
    assert "Nómina electrónica" in text(resp, "ErrorMessage")


def test_payroll_with_its_own_software_is_accepted_and_habilitates_payroll(client, store):
    store.set_settings({**NO_CRYPTO, "hab_invoice": HAB_OK, "need_payroll_adjustments": "0",
                        "payroll_software_id": PAYROLL["software_id"], "payroll_software_pin": PAYROLL["software_pin"],
                        "payroll_test_set_id": PAYROLL["test_set_id"]})
    name, xml = payroll_with(PAYROLL)
    _, root = call(client, "SendTestSetAsync", fileName="n.zip", contentFile=zip_b64(name, xml), testSetId=PAYROLL["test_set_id"])
    assert text(result(client, zip_key(root)), "StatusCode") == "00"
    assert client.get("/api/progress").get_json()["modes"]["payroll"]["state"] == "habilitado"


def test_payroll_waits_for_the_invoice_habilitation(client):
    name, xml = sample("payroll")
    _, root = call(client, "SendTestSetAsync", fileName="n.zip", contentFile=zip_b64(name, xml), testSetId=TEST_SET)
    assert not zip_key(root) and "SBX-HAB-001" in text(root, "ErrorMessage")


def test_completing_the_set_habilitates_and_unlocks_payroll(client, store):
    store.set_settings({"need_credit_notes": "0", "need_debit_notes": "0"})
    assert client.get("/api/progress").get_json()["modes"]["invoice"]["state"] == "registrado"
    name, xml = sample("invoice")
    _, root = call(client, "SendTestSetAsync", fileName="f.zip", contentFile=zip_b64(name, xml), testSetId=TEST_SET)
    assert text(result(client, zip_key(root)), "StatusCode") == "00"
    invoice = client.get("/api/progress").get_json()["modes"]["invoice"]
    assert invoice["state"] == "habilitado" and invoice["habilitated_at"]
    pname, pxml = sample("payroll")
    _, root = call(client, "SendTestSetAsync", fileName="n.zip", contentFile=zip_b64(pname, pxml), testSetId=TEST_SET)
    assert zip_key(root)                                      # ya no lo frena SBX-HAB-001


def test_reset_clears_the_habilitation(client, store):
    habilitate_invoice(store)
    assert client.get("/api/progress").get_json()["modes"]["invoice"]["state"] == "habilitado"
    client.post("/reset")
    assert client.get("/api/progress").get_json()["modes"]["invoice"]["state"] == "registrado"


def test_mode_without_required_documents_needs_no_set(client, store):
    store.set_settings({"need_support_documents": "0", "need_support_adjustments": "0"})
    assert client.get("/api/progress").get_json()["modes"]["support"]["state"] == "habilitado"


# ------------------------------------------------------------------------------ documento soporte
def support_doc(number="SEDS984000001", abs_nit=None, vendor="1047000111", as_invoice_cude=False):
    """Documento soporte (05) armado desde la factura de muestra: vendedor no obligado como proveedor y el adquirente como emisor."""
    _name, xml = sample("invoice")
    root = etree.fromstring(xml)
    root.xpath("//cbc:InvoiceTypeCode", namespaces=NS)[0].text = "05"
    sup = root.xpath("//cac:AccountingSupplierParty//cac:PartyTaxScheme/cbc:CompanyID", namespaces=NS)[0]
    cus = root.xpath("//cac:AccountingCustomerParty//cac:PartyTaxScheme/cbc:CompanyID", namespaces=NS)[0]
    sup.text, cus.text = vendor, abs_nit or META["issuer_nit"]
    cus.set("schemeID", ubl.nit_check_digit(cus.text))                  # el DV acompaña al NIT del adquirente
    parsed = ubl.parse(retarget(etree.tostring(root), number=number))[0]
    root = etree.fromstring(retarget(etree.tostring(root), number=number))
    root.xpath("//cbc:UUID", namespaces=NS)[0].text = ubl.compute_cufe(parsed, "", META["pin"], strict=not as_invoice_cude)[0]
    return etree.tostring(root)


def test_support_document_is_issued_by_the_buyer_and_uses_the_cuds(client, store):
    store.set_settings({"verify_signature": "0"})
    code, errors = send_bill(client, support_doc())
    assert code == "00", errors


def test_support_adjustment_note_follows_the_same_roles_and_cuds(client, store):
    store.set_settings({"verify_signature": "0", "allow_external_references": "1"})
    name, xml = sample("credit_note")
    root = etree.fromstring(xml)
    root.xpath("//cbc:CreditNoteTypeCode", namespaces=NS)[0].text = "95"
    sup = root.xpath("//cac:AccountingSupplierParty//cac:PartyTaxScheme/cbc:CompanyID", namespaces=NS)[0]
    cus = root.xpath("//cac:AccountingCustomerParty//cac:PartyTaxScheme/cbc:CompanyID", namespaces=NS)[0]
    sup.text, cus.text = "1047000111", META["issuer_nit"]
    cus.set("schemeID", ubl.nit_check_digit(cus.text))
    root = etree.fromstring(retarget(etree.tostring(root), number="NAS50"))
    parsed = ubl.parse(etree.tostring(root))[0]
    root.xpath("//cbc:UUID", namespaces=NS)[0].text = ubl.compute_cufe(parsed, "", META["pin"], strict=True)[0]
    code, errors = send_bill(client, etree.tostring(root), name=name)
    assert parsed.kind == "support_adjustment"
    assert "SBX-NIT-001" not in errors and "SBX-CUFE-001" not in errors, errors


def test_support_document_with_the_invoice_cude_is_rejected(client, store):
    store.set_settings({"verify_signature": "0"})
    code, errors = send_bill(client, support_doc(as_invoice_cude=True))
    assert code == "99" and "SBX-CUFE-001" in errors and "CUDS" in errors


def test_support_document_buyer_must_be_the_registered_issuer(client, store):
    store.set_settings({"verify_signature": "0"})
    code, errors = send_bill(client, support_doc(abs_nit="999999999"))
    assert code == "99" and "SBX-NIT-001" in errors and "999999999" in errors


def test_support_document_needs_support_numbering(client, store):
    store.set_settings({"verify_signature": "0"})
    code, errors = send_bill(client, support_doc(number="XX1"))
    assert code == "99" and "SBX-NUM-001" in errors


# ------------------------------------------------------------------------------ servicios de habilitación y producción
def test_production_rejects_a_mode_that_is_not_habilitated(client, store):
    store.set_settings(NO_CRYPTO)
    name, xml = sample("invoice")
    code, errors = send_bill(client, retarget(xml, number="PRD1", env="1"), env="1")
    assert code == "99" and "SBX-HAB-002" in errors and "Facturación electrónica" in errors


def test_each_service_demands_its_own_environment(client, store):
    store.set_settings(NO_CRYPTO)
    habilitate_invoice(store)
    name, xml = sample("invoice")
    code, errors = send_bill(client, xml, env="1")                                    # ambiente 2 al servicio de producción
    assert code == "99" and "SBX-ENV-001" in errors and "producción" in errors
    code, errors = send_bill(client, retarget(xml, number="PRD2", env="1"), env="2")  # ambiente 1 al de habilitación
    assert code == "99" and "SBX-ENV-001" in errors and "habilitación" in errors


def test_send_test_set_does_not_exist_in_production(client):
    r, root = call(client, "SendTestSetAsync", env="1", fileName="f.zip", contentFile=zip_b64(*sample("invoice")), testSetId=TEST_SET)
    assert r.status_code == 400 and "solo existe en el servicio de habilitación" in text(root, "Text")


def test_production_wsdl_points_to_the_production_service(client):
    wsdl = client.get("/prod/WcfDianCustomerServices.svc?wsdl").data.decode()
    assert "/prod/WcfDianCustomerServices.svc" in wsdl


# ------------------------------------------------------------------------------ numeración de producción
def request_range(client, **body):
    return client.post("/api/ranges/request", json={"kind": "invoice", "prefix": "PRD", "from_number": 1, "to_number": 1000, **body})


def test_production_numbering_needs_request_and_association(client, store):
    store.set_settings(NO_CRYPTO)
    habilitate_invoice(store)
    name, xml = sample("invoice")
    doc = lambda number: retarget(xml, number=number, env="1")     # noqa: E731
    code, errors = send_bill(client, doc("PRD1"), env="1")
    assert code == "99" and "SBX-NUM-001" in errors and "producción" in errors          # no hay numeración de producción
    r = request_range(client)
    assert r.status_code == 201
    rng = r.get_json()
    assert rng["environment"] == "1" and not rng["associated"] and len(rng["technical_key"]) == 40 and rng["resolution"]
    code, errors = send_bill(client, doc("PRD2"), env="1")
    assert code == "99" and "SBX-NUM-003" in errors and "Asociar prefijos" in errors     # autorizada, sin asociar
    assert client.post(f"/api/ranges/{rng['id']}/associate").status_code == 200
    code, errors = send_bill(client, doc("PRD3"), env="1")
    assert code == "00", errors
    code, errors = send_bill(client, doc("PRD5000"), env="1")                            # fuera del rango autorizado
    assert code == "99" and "SBX-NUM-001" in errors


def test_cufe_in_production_uses_the_technical_key_of_its_resolution(client, store):
    habilitate_invoice(store)
    store.set_settings({"verify_signature": "0"})
    rng = request_range(client).get_json()
    client.post(f"/api/ranges/{rng['id']}/associate")
    name, xml = sample("invoice")
    code, errors = send_bill(client, retarget(xml, number="PRD7", env="1"), env="1")
    assert code == "99" and "SBX-CUFE-001" in errors            # el CUFE de la muestra no usa la clave de esta resolución


def test_requesting_production_numbering_needs_a_habilitated_software(client):
    r = request_range(client)
    assert r.status_code == 400 and "debe estar habilitado" in r.get_json()["errors"][0]


def test_support_numbering_follows_the_support_habilitation(client, store):
    habilitate_invoice(store)
    assert request_range(client, kind="support", prefix="DSP").status_code == 400      # soporte aún sin set
    store.set_settings({"hab_support": HAB_OK})
    assert request_range(client, kind="support", prefix="DSP").status_code == 201


@pytest.mark.parametrize("body, fragment", [
    ({"prefix": "TOOLONG"}, "1 a 4 letras o números"),
    ({"prefix": "P-1"}, "1 a 4 letras o números"),
    ({"from_number": 500, "to_number": 100}, "0 < desde < hasta"),
    ({"kind": "payroll"}, "Tipo de numeración desconocido"),
])
def test_requested_range_is_validated(client, store, body, fragment):
    habilitate_invoice(store)
    r = request_range(client, **body)
    assert r.status_code == 400 and fragment in " ".join(r.get_json()["errors"])


def test_overlapping_production_ranges_are_refused(client, store):
    habilitate_invoice(store)
    assert request_range(client).status_code == 201
    r = request_range(client, from_number=500, to_number=2000)
    assert r.status_code == 400 and "se cruza" in r.get_json()["errors"][0]


def test_associating_unknown_range_fails(client):
    assert client.post("/api/ranges/9999/associate").status_code == 400


def test_range_rules():
    base = {"kind": "invoice", "environment": "1", "prefix": "AB", "from_number": 1, "to_number": 9, "resolution": "123",
            "technical_key": "k"}
    assert hab.range_errors(base) == []
    assert any("clave técnica" in e for e in hab.range_errors({**base, "technical_key": ""}))
    assert hab.range_errors({**base, "kind": "support", "technical_key": ""}) == []
    assert any("resolución" in e for e in hab.range_errors({**base, "resolution": ""}))
    assert any("vigencia" in e.lower() for e in hab.range_errors({**base, "valid_from": "2030-01-01", "valid_to": "2020-01-01"}))
    assert any("no está habilitado" in e for e in hab.range_errors({**base, "associated": 1}, lambda kind: False))


# ------------------------------------------------------------------------------ GetNumberingRange
def numbering(client, env="2", account=None, provider=None, software=None):
    _, root = call(client, "GetNumberingRange", env=env, accountCode=account or META["issuer_nit"],
                   accountCodeT=provider or META["issuer_nit"], softwareCode=software or META["software_id"])
    return text(root, "OperationCode"), root


def test_numbering_range_answers_with_the_dian_operation_codes(client, store):
    assert numbering(client)[0] == "100"
    assert numbering(client, provider="999999999")[0] == "401"          # el proveedor no puede consultar ese NIT
    assert numbering(client, software="no-registrado")[0] == "303"      # el software no es de ese proveedor
    assert numbering(client, account="800000001")[0] == "301"           # ese NIT no tiene rangos
    assert numbering(client, env="1")[0] == "301"                       # sin numeración de producción


def test_numbering_range_in_production_returns_only_associated_prefixes(client, store):
    habilitate_invoice(store)
    rng = request_range(client).get_json()
    assert numbering(client, env="1")[0] == "302"                       # autorizado, sin asociar al software
    client.post(f"/api/ranges/{rng['id']}/associate")
    code, root = numbering(client, env="1")
    assert code == "100" and text(root, "Prefix") == "PRD" and text(root, "TechnicalKey") == rng["technical_key"]
    assert "SETP" not in text(root, "Prefix")                           # la de habilitación no se mezcla
    assert text(numbering(client, env="2")[1], "Prefix") == "SETP"


def test_numbering_range_depends_on_the_software_mode(client, store):
    store.set_settings({"support_software_id": PAYROLL["software_id"], "support_software_pin": "1",
                        "support_test_set_id": PAYROLL["test_set_id"]})
    code, root = numbering(client, software=PAYROLL["software_id"])     # software de documento soporte
    assert code == "100" and text(root, "Prefix") == "SEDS"
    store.set_settings({"payroll_software_id": "22222222-2222-4222-8222-222222222222", "payroll_software_pin": "1"})
    assert numbering(client, software="22222222-2222-4222-8222-222222222222")[0] == "301"   # la nómina no lleva numeración


# ------------------------------------------------------------------------------ interfaz y API
def test_settings_page_rejects_invalid_ranges_without_saving(client, store):
    before = store.ranges()
    form = {"issuer_nit": META["issuer_nit"], "r_prefix_0": "TOOLONG", "r_from_0": "1", "r_to_0": "9", "r_kind_0": "invoice", "r_env_0": "2"}
    r = client.post("/settings", data=form, follow_redirects=True)
    assert "1 a 4 letras o números" in r.get_data(as_text=True)
    assert store.ranges() == before


def test_settings_page_cannot_associate_production_prefix_before_habilitation(client, store):
    form = {"r_prefix_0": "PRD", "r_from_0": "1", "r_to_0": "9", "r_kind_0": "invoice", "r_env_0": "1", "r_assoc_0": "on",
            "r_resolution_0": "123", "r_key_0": "k"}
    r = client.post("/settings", data=form, follow_redirects=True)
    assert "no está habilitado" in r.get_data(as_text=True)


def test_settings_page_saves_per_mode_software_and_ranges(client, store):
    form = {"payroll_software_id": PAYROLL["software_id"], "payroll_software_pin": "54321", "payroll_test_set_id": PAYROLL["test_set_id"],
            "need_payrolls": "2", "strict_habilitation": "on",
            "r_prefix_0": "SETP", "r_from_0": "1", "r_to_0": "9", "r_kind_0": "invoice", "r_env_0": "2", "r_assoc_0": "on"}
    client.post("/settings", data=form)
    s = store.settings()
    assert s["payroll_software_id"] == PAYROLL["software_id"] and s["need_payrolls"] == "2"
    assert s["strict_habilitation"] == "1"
    assert [(r["prefix"], r["environment"], r["kind"]) for r in store.ranges()] == [("SETP", "2", "invoice")]


def test_settings_form_shows_every_flag_it_saves(client):
    """Una casilla que el formulario no muestra se guarda apagada al guardar: la habilitación estricta se apagaba sola."""
    from sandbox.app import SETTINGS_FLAGS
    page = client.get("/settings").get_data(as_text=True)
    for flag in SETTINGS_FLAGS:
        assert f'name="{flag}"' in page, flag
    assert 'name="strict_habilitation" checked' in page                  # viene encendida de fábrica


def test_saving_the_page_as_a_browser_does_keeps_strict_habilitation(client, store):
    """Reenvía solo lo que el navegador manda: las casillas marcadas y los campos de texto."""
    import re
    page = client.get("/settings").get_data(as_text=True)
    form = {m.group(1): "on" for m in re.finditer(r'<input type="checkbox" name="([a-z_0-9]+)" checked', page)}
    form.update({m.group(1): m.group(2) for m in re.finditer(r'<input type="text" name="([a-z_0-9]+)" value="([^"]*)"', page)})
    assert client.post("/settings", data=form).status_code == 302
    assert store.settings()["strict_habilitation"] == "1"


def test_ui_pages_with_habilitation(client, store):
    habilitate_invoice(store)
    rng = request_range(client).get_json()
    for url in ("/", "/connect", "/readiness", "/settings"):
        page = client.get(url).get_data(as_text=True)
        assert "Facturación electrónica" in page, url
    assert client.post("/ranges/request", data={"kind": "invoice", "prefix": "XY", "from_number": "1", "to_number": "9"},
                       follow_redirects=True).status_code == 200
    assert client.post(f"/ranges/{rng['id']}/associate", follow_redirects=True).status_code == 200
    assert store.range(rng["id"])["associated"] == 1
    checks = {c["key"]: c for c in client.get("/api/readiness").get_json()["checks"]}
    assert checks["hab_invoice"]["ok"] and checks["production_numbering"]["ok"] and not checks["hab_payroll"]["ok"]


def test_credentials_api_lists_both_services_and_each_software(client, store):
    store.set_settings({"payroll_software_id": PAYROLL["software_id"], "payroll_software_pin": PAYROLL["software_pin"],
                        "payroll_test_set_id": PAYROLL["test_set_id"]})
    c = client.get("/api/credentials").get_json()
    assert c["soap_url"].endswith("/WcfDianCustomerServices.svc") and c["soap_url_production"].endswith("/prod/WcfDianCustomerServices.svc")
    assert c["strict_habilitation"] is True
    assert c["software"]["payroll"]["software_id"] == PAYROLL["software_id"]
    assert c["software"]["support"]["software_id"] == META["software_id"]          # vacío: usa el de facturación
    assert c["software_id"] == c["software"]["invoice"]["software_id"]              # compatibilidad con clientes anteriores
    assert c["habilitation"]["invoice"]["state"] == "registrado"
    assert {r["kind"] for r in c["numbering_ranges"]} == {"invoice", "support"}


# ------------------------------------------------------------------------------ compatibilidad y migración
def test_legacy_behaviour_when_strict_is_off(client, store):
    store.set_settings({"strict_habilitation": "0", "need_credit_notes": "0", "need_debit_notes": "0"})
    name, xml = sample("payroll")
    _, root = call(client, "SendTestSetAsync", fileName="n.zip", contentFile=zip_b64(name, xml), testSetId=TEST_SET)
    assert zip_key(root)                                                          # la nómina no espera la facturación
    code, errors = send_bill(client, retarget(sample("invoice")[1], number="PRD9", env="1"), env="1")
    assert code == "99" and "SBX-ENV-001" in errors and "debe ser 2" in errors   # como antes: exige ambiente 2
    assert numbering(client, provider="x", software="y")[0] == "100"             # sin validar quién consulta


def test_old_database_gets_the_new_range_columns(tmp_path):
    path = str(tmp_path / "old.db")
    cx = sqlite3.connect(path)
    cx.executescript("""CREATE TABLE ranges (id INTEGER PRIMARY KEY AUTOINCREMENT, resolution TEXT, prefix TEXT, from_number INTEGER,
        to_number INTEGER, valid_from TEXT, valid_to TEXT, technical_key TEXT);
        INSERT INTO ranges(resolution, prefix, from_number, to_number, valid_from, valid_to, technical_key)
        VALUES ('1', 'OLD', 1, 9, '2020-01-01', '2030-01-01', '');""")
    cx.commit()
    cx.close()
    rows = Store(path).ranges()
    assert [(r["prefix"], r["kind"], r["environment"], r["associated"]) for r in rows] == [("OLD", "invoice", "2", 1)]


def test_random_credentials_are_distinct_per_mode(monkeypatch, tmp_path):
    monkeypatch.delenv("SANDBOX_FIXED_CREDENTIALS", raising=False)
    s = Store(str(tmp_path / "r.db")).settings()
    ids = {s["software_id"], s["support_software_id"], s["payroll_software_id"]}
    tests = {s["test_set_id"], s["support_test_set_id"], s["payroll_test_set_id"]}
    assert len(ids) == 3 and len(tests) == 3 and all(s[f"{m}_software_pin"] for m in ("support", "payroll"))
