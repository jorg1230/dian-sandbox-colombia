"""Nombre del ZIP y del XML (anexo 6.5.7 y 6.5.8) y un solo documento por ZIP en el servicio síncrono."""
import base64
import io
import zipfile
from pathlib import Path

from tests.conftest import soap

from sandbox.official import files

FIXTURE = (Path(__file__).parent / "fixtures" / "odoo" / "invoice.xml").read_bytes()


def codes(findings):
    return [f.code for f in findings]


def test_zip_name():
    assert files.zip_name_findings("z0900000001" + "000" + "26" + "0000000a.zip") == []
    assert codes(files.zip_name_findings("z09000000010002600000a.zip")) == ["SBX-FILE-001"]       # le falta un dígito
    assert codes(files.zip_name_findings("facturas.zip")) == ["SBX-FILE-001"]
    assert codes(files.zip_name_findings("z090000000100026" + "00000000.zip")) == ["SBX-FILE-004"]


def test_xml_name_prefix_nit_and_sequence():
    assert files.xml_name_findings("fv0900000001000260000000a.xml", "invoice", "900000001") == []
    assert codes(files.xml_name_findings("nc0900000001000260000000a.xml", "invoice", "900000001")) == ["SBX-FILE-002"]     # prefijo de nota crédito
    assert codes(files.xml_name_findings("fv0900000002000260000000a.xml", "invoice", "900000001")) == ["SBX-FILE-003"]    # otro NIT
    assert codes(files.xml_name_findings("fv090000000100026" + "00000000.xml", "invoice", "900000001")) == ["SBX-FILE-004"]
    assert files.xml_name_findings("ds0900000001000260000000a.xml", "support_document", "900000001") == []
    assert files.xml_name_findings("cualquiera.xml", "unknown_kind", "1") == []                                         # sin regla para ese tipo


def _zip(*names):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, FIXTURE)
    return base64.b64encode(buf.getvalue()).decode()


def test_sync_service_takes_one_document_per_zip(app, client, store):
    store.set_settings({"official_rules": "1"})
    body = client.post("/WcfDianCustomerServices.svc", data=soap("SendBillSync", fileName="z0900000001000260000000a.zip",
                                                                    contentFile=_zip("a.xml", "b.xml")),
                       content_type="application/soap+xml").get_data(as_text=True)
    assert "SBX-ZIP-001" in body and "<b:IsValid>false</b:IsValid>" in body


def test_responses_carry_the_wcf_action_header(client):
    body = client.post("/WcfDianCustomerServices.svc", data=soap("GetStatus", trackId="x"), content_type="application/soap+xml").get_data(as_text=True)
    assert "IWcfDianCustomerServices/GetStatusResponse</a:Action>" in body


def test_async_services_take_up_to_fifty_documents(client, store):
    store.set_settings({"official_rules": "1"})
    big = client.post("/WcfDianCustomerServices.svc", data=soap("SendBillAsync", fileName="z0900000001000260000000a.zip",
                                                                   contentFile=_zip(*[f"{i}.xml" for i in range(51)])),
                      content_type="application/soap+xml").get_data(as_text=True)
    assert "SBX-ZIP-002" in big and "<b:ZipKey/>" in big
    empty = client.post("/WcfDianCustomerServices.svc", data=soap("SendBillAsync", fileName="z0900000001000260000000a.zip",
                                                                    contentFile=_zip()),
                        content_type="application/soap+xml").get_data(as_text=True)
    assert "SBX-ZIP-003" in empty
    assert files.zip_count_findings(50, sync=False) == [] and files.zip_count_findings(1, sync=True) == []
