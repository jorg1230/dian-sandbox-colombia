"""Servicio SOAP que imita al WCF de la DIAN (habilitación): SendTestSetAsync, SendBillSync,
GetStatusZip, GetStatus, GetNumberingRange y SendEventUpdateStatus."""
from __future__ import annotations

import base64
import io
import re
import uuid
import zipfile
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from lxml import etree

from . import TAG
from . import habilitacion as hab
from . import ubl
from .official import files
from .processor import Processor

WCF_NS = "http://wcf.dian.colombia"
SOAP_NS = "http://www.w3.org/2003/05/soap-envelope"


class SoapFault(Exception):
    """Falla SOAP que el cliente debe ver tal cual (operación inexistente en ese servicio, por ejemplo)."""


def _now_z() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def envelope(body_xml: str) -> bytes:
    """Sobre SOAP con los prefijos que usa la DIAN (s, o, u, b, c) para que los clientes lo lean igual.

    Como WCF, la respuesta de una operación lleva ``a:Action`` (WS-Addressing) con la acción de su mensaje de salida.
    """
    op = re.match(r"<(\w+Response)\b", body_xml)
    action = (f'<a:Action s:mustUnderstand="1">{WCF_NS}/IWcfDianCustomerServices/{op[1]}</a:Action>' if op else "")
    return (
        '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:a="http://www.w3.org/2005/08/addressing" '
        'xmlns:o="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd" '
        'xmlns:u="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">'
        '<s:Header>%s<o:Security><u:Timestamp><u:Created>%s</u:Created></u:Timestamp></o:Security></s:Header>'
        "<s:Body>%s</s:Body></s:Envelope>" % (action, _now_z(), body_xml)
    ).encode("utf-8")


def fault(reason: str, code: str = "s:Sender") -> bytes:
    return envelope(
        f'<s:Fault><s:Code><s:Value>{code}</s:Value></s:Code>'
        f'<s:Reason><s:Text xml:lang="es">{escape(TAG + " " + reason)}</s:Text></s:Reason></s:Fault>')


def _errors_xml(messages: list[str]) -> str:
    if not messages:
        return "<b:ErrorMessage/>"
    return "<b:ErrorMessage>" + "".join(f"<c:string>{escape(m)}</c:string>" for m in messages) + "</b:ErrorMessage>"


def _line(f: dict) -> str:
    """Una línea de ``ErrorMessage``. Las reglas oficiales se informan como la DIAN: «Regla: FAD06, Rechazo: …»."""
    if f["code"].startswith("SBX-"):
        return f"{f['code']}: {f['message']}"
    return f"Regla: {f['code']}, {'Rechazo' if f['severity'] == 'error' else 'Notificación'}: {f['message']}"


def dian_response_xml(doc: dict, wrapper: str = "b:DianResponse") -> str:
    """Bloque DianResponse/Result de un documento procesado."""
    valid = bool(doc["is_valid"])
    errors = [_line(f) for f in doc["findings"] if f["severity"] == "error"]
    warns = [_line(f) for f in doc["findings"] if f["severity"] == "warning"]
    desc = "Procesado Correctamente." if valid else "Validación contiene errores en campos mandatorios."
    msg = f"{TAG} {'Documento aceptado por el simulador.' if valid else 'Documento rechazado por el simulador.'}"
    app = _application_response(doc)
    return (
        f"<{wrapper}>"
        f"<b:ErrorMessage>{''.join(f'<c:string>{escape(m)}</c:string>' for m in errors + warns)}</b:ErrorMessage>"
        f"<b:IsValid>{'true' if valid else 'false'}</b:IsValid>"
        f"<b:StatusCode>{'00' if valid else '99'}</b:StatusCode>"
        f"<b:StatusDescription>{escape(desc)}</b:StatusDescription>"
        f"<b:StatusMessage>{escape(msg)}</b:StatusMessage>"
        f"<b:XmlBase64Bytes>{base64.b64encode(app).decode()}</b:XmlBase64Bytes>"
        f"<b:XmlBytes i:nil=\"true\" xmlns:i=\"http://www.w3.org/2001/XMLSchema-instance\"/>"
        f"<b:XmlDocumentKey>{escape(doc.get('uuid') or '')}</b:XmlDocumentKey>"
        f"<b:XmlFileName>{escape(doc.get('file_name') or '')}</b:XmlFileName>"
        f"</{wrapper}>"
    )


def _application_response(doc: dict) -> bytes:
    """ApplicationResponse mínimo (no firmado por la DIAN; el simulador no tiene su certificado)."""
    code = "02" if doc["is_valid"] else "04"
    text = "Documento validado por la DIAN" if doc["is_valid"] else "Documento rechazado por la DIAN"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<ApplicationResponse xmlns="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2" '
        'xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
        'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">'
        f"<cbc:Note>{TAG} Respuesta simulada; no tiene validez ante la DIAN.</cbc:Note>"
        f"<cbc:ID>{doc['id']}</cbc:ID><cbc:UUID>{escape(doc.get('uuid') or '')}</cbc:UUID>"
        f"<cbc:IssueDate>{datetime.now(timezone.utc).date()}</cbc:IssueDate>"
        f"<cac:DocumentResponse><cac:Response><cbc:ResponseCode>{code}</cbc:ResponseCode>"
        f"<cbc:Description>{text}</cbc:Description></cac:Response></cac:DocumentResponse>"
        "</ApplicationResponse>").encode("utf-8")


def _first(root, name):
    r = root.xpath(f"//*[local-name()='{name}']")
    return r[0] if r else None


def _val(root, name) -> str:
    n = _first(root, name)
    return (n.text or "").strip() if n is not None else ""


def unzip_documents(content_b64: str) -> list[tuple[str, bytes]]:
    raw = base64.b64decode("".join(content_b64.split()))
    out = []
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".xml"):
                continue
            out.append((info.filename, zf.read(info)))
    return out


class DianService:
    def __init__(self, processor: Processor):
        self.p = processor
        self.store = processor.store

    # ------------------------------------------------------------------ entrada
    def handle(self, body: bytes, soap_action: str = "", env: str = "2") -> tuple[bytes, int]:
        """``env`` es el servicio al que llegó la solicitud: "2" habilitación, "1" producción."""
        try:
            root = etree.fromstring(body, parser=etree.XMLParser(resolve_entities=False, no_network=True))
        except etree.XMLSyntaxError:
            return fault("El cuerpo de la solicitud no es un XML SOAP válido."), 400
        bodies = root.xpath("//*[local-name()='Body']/*")
        if not bodies:
            return fault("La solicitud SOAP no tiene cuerpo."), 400
        op = etree.QName(bodies[0]).localname
        handler = {
            "SendTestSetAsync": self.send_test_set_async,
            "SendBillSync": self.send_bill_sync,
            "SendBillAsync": self.send_bill_async,
            "GetStatusZip": self.get_status_zip,
            "GetStatus": self.get_status,
            "GetNumberingRange": self.get_numbering_range,
            "SendEventUpdateStatus": self.send_event,
            "SendNominaSync": self.send_bill_sync,
        }.get(op)
        if not handler:
            return fault(f"Operación no soportada por el simulador: {op}"), 400
        self.store.log_op(op)
        try:
            return handler(bodies[0], env), 200
        except SoapFault as exc:
            return fault(str(exc)), 400
        except (ValueError, zipfile.BadZipFile) as exc:
            return fault(f"Contenido inválido: {exc}"), 400

    # ---------------------------------------------------------------- operaciones
    def _test_set_errors(self, docs: list[tuple[str, bytes]], test_set: str) -> list[str]:
        """TestSetId de cada documento (el de su modo) y, con habilitación estricta, la nómina solo con la facturación habilitada."""
        s = self.store.settings()
        strict = hab.is_strict(s)
        errors: list[str] = []
        for _name, xml in docs:
            parsed, _root, _f = ubl.parse(xml)
            mode = hab.MODE_OF_KIND.get(parsed.kind) if parsed else None
            expected = hab.creds(s, mode if strict else None)[2]
            if expected and test_set != expected:
                where = f" para {hab.MODE_LABELS[mode]}" if strict and mode else ""
                errors.append(f"{TAG} El TestSetId enviado no corresponde al registrado para este software{where}.")
            if strict and mode == "payroll" and not self.p.habilitado("invoice"):
                errors.append(f"{TAG} SBX-HAB-001: para habilitar la nómina electrónica primero debe estar habilitado como "
                              "facturador electrónico.")
        return list(dict.fromkeys(errors))

    def send_test_set_async(self, node, env: str = "2") -> bytes:
        file_name, content, test_set = _val(node, "fileName"), _val(node, "contentFile"), _val(node, "testSetId")
        if env == "1" and hab.is_strict(self.store.settings()):
            raise SoapFault("SendTestSetAsync solo existe en el servicio de habilitación; en producción use SendBillSync.")
        if not content:
            raise ValueError("falta contentFile")
        docs = unzip_documents(content)
        errors = [_line({"code": f.code, "message": f.message, "severity": "error"}) for f in self._zip_findings(docs, sync=False)]
        errors += self._test_set_errors(docs, test_set)
        if errors:
            return envelope(
                '<SendTestSetAsyncResponse xmlns="http://wcf.dian.colombia">'
                '<SendTestSetAsyncResult xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
                'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays">'
                + _errors_xml(errors) + "<b:ZipKey/></SendTestSetAsyncResult></SendTestSetAsyncResponse>")
        zip_key = str(uuid.uuid4())
        for name, xml in docs:
            self.p.process(xml, file_name=name, zip_key=zip_key, test_set_id=test_set, via="SendTestSetAsync", env=env, zip_name=file_name)
        return envelope(
            '<SendTestSetAsyncResponse xmlns="http://wcf.dian.colombia">'
            '<SendTestSetAsyncResult xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays">'
            f"<b:ErrorMessageList/><b:ZipKey>{zip_key}</b:ZipKey></SendTestSetAsyncResult>"
            "</SendTestSetAsyncResponse>")

    def send_bill_async(self, node, env: str = "2") -> bytes:
        content = _val(node, "contentFile")
        zip_key = str(uuid.uuid4())
        docs = unzip_documents(content)
        problems = self._zip_findings(docs, sync=False)
        if problems:
            return envelope(
                '<SendBillAsyncResponse xmlns="http://wcf.dian.colombia">'
                '<SendBillAsyncResult xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
                'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays">'
                + _errors_xml([_line({"code": f.code, "message": f.message, "severity": "error"}) for f in problems])
                + "<b:ZipKey/></SendBillAsyncResult></SendBillAsyncResponse>")
        for name, xml in docs:
            self.p.process(xml, file_name=name, zip_key=zip_key, test_set_id="", via="SendBillAsync", env=env, zip_name=_val(node, "fileName"))
        return envelope(
            '<SendBillAsyncResponse xmlns="http://wcf.dian.colombia">'
            '<SendBillAsyncResult xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays">'
            f"<b:ErrorMessageList/><b:ZipKey>{zip_key}</b:ZipKey></SendBillAsyncResult></SendBillAsyncResponse>")

    def send_bill_sync(self, node, env: str = "2") -> bytes:
        content = _val(node, "contentFile")
        op = etree.QName(node).localname
        docs = unzip_documents(content)
        if not docs:
            raise ValueError("el zip no contiene ningún XML")
        problems = self._zip_findings(docs, sync=True)
        if problems:
            return self._sync_refusal(op, problems[0])
        doc = self.p.process(docs[0][1], file_name=docs[0][0], zip_key="", test_set_id="", via=op, env=env, zip_name=_val(node, "fileName"))
        return envelope(
            f'<{op}Response xmlns="http://wcf.dian.colombia">'
            f'<{op}Result xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays" '
            f'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">'
            + dian_response_xml(doc, wrapper="b:Content").replace("<b:Content>", "").replace("</b:Content>", "")
            + f"</{op}Result></{op}Response>")

    def _zip_findings(self, docs, sync: bool) -> list:
        return files.zip_count_findings(len(docs), sync) if self.store.settings().get("official_rules", "0") in ("1", "true", "on") else []

    def _sync_refusal(self, op: str, finding) -> bytes:
        """Rechazo del servicio síncrono antes de leer ningún documento (ZIP vacío o con más de un XML)."""
        doc = {"id": 0, "is_valid": 0, "uuid": "", "file_name": "",
               "findings": [{"code": finding.code, "message": finding.message, "severity": "error"}]}
        return envelope(
            f'<{op}Response xmlns="http://wcf.dian.colombia">'
            f'<{op}Result xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays" '
            'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">'
            + dian_response_xml(doc, wrapper="b:Content").replace("<b:Content>", "").replace("</b:Content>", "")
            + f"</{op}Result></{op}Response>")

    def get_status_zip(self, node, env: str = "2") -> bytes:
        track = _val(node, "trackId")
        docs = self.store.by_zip_key(track)
        inner = "".join(dian_response_xml(d) for d in docs) if docs else (
            "<b:DianResponse><b:IsValid>false</b:IsValid><b:StatusCode>90</b:StatusCode>"
            f"<b:StatusDescription>TrackId no encontrado.</b:StatusDescription>"
            f"<b:StatusMessage>{escape(TAG)} No existe un envío con ese ZipKey.</b:StatusMessage></b:DianResponse>")
        return envelope(
            '<GetStatusZipResponse xmlns="http://wcf.dian.colombia">'
            '<GetStatusZipResult xmlns:b="http://schemas.datacontract.org/2004/07/DianResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays" '
            f'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">{inner}</GetStatusZipResult></GetStatusZipResponse>')

    def get_status(self, node, env: str = "2") -> bytes:
        track = _val(node, "trackId")
        d = self.store.by_track_id(track)
        if d:
            inner = dian_response_xml(d, wrapper="b:Content").replace("<b:Content>", "").replace("</b:Content>", "")
        else:
            inner = ("<b:IsValid>false</b:IsValid><b:StatusCode>90</b:StatusCode>"
                     "<b:StatusDescription>TrackId no encontrado.</b:StatusDescription>"
                     f"<b:StatusMessage>{escape(TAG)} No existe un documento con ese identificador.</b:StatusMessage>")
        return envelope(
            '<GetStatusResponse xmlns="http://wcf.dian.colombia">'
            '<GetStatusResult xmlns:b="http://schemas.datacontract.org/2004/07/DianResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays" '
            f'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">{inner}</GetStatusResult></GetStatusResponse>')

    #: OperationCode de GetNumberingRange (Anexo técnico, numeral 7.15.3) y su texto en el simulador.
    NUMBERING_MESSAGES = {
        "100": "Consulta simulada", "301": "No se encontró ningún rango de numeración para el NIT consultado.",
        "302": "No hay prefijos asociados al código del software.",
        "303": "El código del software no corresponde al NIT del proveedor.",
        "401": "El NIT del proveedor no está autorizado para consultar los rangos de ese NIT.",
    }

    def _numbering_ranges(self, node, env: str) -> tuple[str, list[dict]]:
        """Con habilitación estricta responde como la DIAN: solo rangos del NIT, del ambiente y del tipo del software,
        ya asociados a él; si no hay, el código dice por qué (301, 302, 303 o 401)."""
        s = self.store.settings()
        ranges = self.store.ranges()
        if not hab.is_strict(s):
            return "100", ranges
        account, provider, software = _val(node, "accountCode"), _val(node, "accountCodeT"), _val(node, "softwareCode")
        issuer = s.get("issuer_nit", "")
        authorized = {n for n in (issuer, s.get("provider_nit") or issuer) if n}
        if provider not in authorized:
            return "401", []
        mode = hab.mode_of_software(s, software)
        if mode is None:
            return "303", []
        if issuer and account != issuer:
            return "301", []
        kind = {"invoice": "invoice", "support": "support"}.get(mode)       # la nómina no lleva numeración autorizada
        mine = [r for r in ranges if r["kind"] == kind and r["environment"] == env]
        if not mine:
            return "301", []
        associated = [r for r in mine if r["associated"] or env == "2"]     # solo en producción hay que asociar el prefijo
        return ("100", associated) if associated else ("302", [])

    def get_numbering_range(self, node, env: str = "2") -> bytes:
        code, ranges = self._numbering_ranges(node, env)
        items = ""
        for r in ranges:
            key = r.get("technical_key") or self.store.settings().get("technical_key", "")
            items += (
                "<c:NumberRangeResponse>"
                f"<c:ResolutionNumber>{escape(str(r['resolution']))}</c:ResolutionNumber>"
                f"<c:ResolutionDate>{escape(str(r['valid_from']))}</c:ResolutionDate>"
                f"<c:Prefix>{escape(str(r['prefix']))}</c:Prefix>"
                f"<c:FromNumber>{r['from_number']}</c:FromNumber><c:ToNumber>{r['to_number']}</c:ToNumber>"
                f"<c:ValidDateFrom>{escape(str(r['valid_from']))}</c:ValidDateFrom>"
                f"<c:ValidDateTo>{escape(str(r['valid_to']))}</c:ValidDateTo>"
                f"<c:TechnicalKey>{escape(key)}</c:TechnicalKey></c:NumberRangeResponse>")
        return envelope(
            '<GetNumberingRangeResponse xmlns="http://wcf.dian.colombia">'
            '<GetNumberingRangeResult xmlns:b="http://schemas.datacontract.org/2004/07/NumberRangeResponse" '
            'xmlns:c="http://schemas.datacontract.org/2004/07/NumberRangeResponse">'
            f"<b:OperationCode>{code}</b:OperationCode>"
            f"<b:OperationDescription>{escape(TAG)} {escape(self.NUMBERING_MESSAGES[code])}</b:OperationDescription>"
            f"<b:ResponseList>{items}</b:ResponseList></GetNumberingRangeResult></GetNumberingRangeResponse>")

    def send_event(self, node, env: str = "2") -> bytes:
        content = _val(node, "contentFile")
        docs = unzip_documents(content)
        if not docs:
            raise ValueError("el zip no contiene ningún XML")
        doc = self.p.process(docs[0][1], file_name=docs[0][0], zip_key="", test_set_id="", via="SendEventUpdateStatus", env=env)
        return envelope(
            '<SendEventUpdateStatusResponse xmlns="http://wcf.dian.colombia">'
            '<SendEventUpdateStatusResult xmlns:b="http://schemas.datacontract.org/2004/07/UploadDocumentResponse" '
            'xmlns:c="http://schemas.microsoft.com/2003/10/Serialization/Arrays" '
            'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">'
            + dian_response_xml(doc, wrapper="b:Content").replace("<b:Content>", "").replace("</b:Content>", "")
            + "</SendEventUpdateStatusResult></SendEventUpdateStatusResponse>")


WSDL = """<?xml version="1.0" encoding="utf-8"?>
<!-- {tag} WSDL simplificado del simulador. No es el WSDL oficial de la DIAN. -->
<wsdl:definitions xmlns:wsdl="http://schemas.xmlsoap.org/wsdl/" xmlns:soap12="http://schemas.xmlsoap.org/wsdl/soap12/"
    xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:tns="{ns}" targetNamespace="{ns}"
    name="WcfDianCustomerServices">
  <wsdl:types><xs:schema elementFormDefault="qualified" targetNamespace="{ns}">
{elements}
  </xs:schema></wsdl:types>
{messages}
  <wsdl:portType name="IWcfDianCustomerServices">
{port_ops}
  </wsdl:portType>
  <wsdl:binding name="WcfDianCustomerServices" type="tns:IWcfDianCustomerServices">
    <soap12:binding transport="http://schemas.xmlsoap.org/soap/http"/>
{bind_ops}
  </wsdl:binding>
  <wsdl:service name="WcfDianCustomerServices">
    <wsdl:port name="WcfDianCustomerServices" binding="tns:WcfDianCustomerServices">
      <soap12:address location="{location}"/>
    </wsdl:port>
  </wsdl:service>
</wsdl:definitions>
"""

OPERATIONS = {
    "SendTestSetAsync": ["fileName", "contentFile", "testSetId"],
    "SendBillSync": ["fileName", "contentFile"],
    "SendBillAsync": ["fileName", "contentFile"],
    "SendEventUpdateStatus": ["contentFile"],
    "GetStatusZip": ["trackId"],
    "GetStatus": ["trackId"],
    "GetNumberingRange": ["accountCode", "accountCodeT", "softwareCode"],
}


def build_wsdl(location: str) -> str:
    elements, messages, port_ops, bind_ops = [], [], [], []
    for op, fields in OPERATIONS.items():
        inner = "".join(f'<xs:element minOccurs="0" name="{f}" type="xs:string"/>' for f in fields)
        elements.append(f'    <xs:element name="{op}"><xs:complexType><xs:sequence>{inner}</xs:sequence>'
                        f'</xs:complexType></xs:element>')
        elements.append(f'    <xs:element name="{op}Response"><xs:complexType><xs:sequence>'
                        f'<xs:any minOccurs="0" processContents="lax"/></xs:sequence></xs:complexType></xs:element>')
        messages.append(f'  <wsdl:message name="IWcf_{op}_InputMessage"><wsdl:part name="parameters" '
                        f'element="tns:{op}"/></wsdl:message>')
        messages.append(f'  <wsdl:message name="IWcf_{op}_OutputMessage"><wsdl:part name="parameters" '
                        f'element="tns:{op}Response"/></wsdl:message>')
        port_ops.append(f'    <wsdl:operation name="{op}"><wsdl:input wsaw:Action="{WCF_NS}/IWcfDianCustomerServices/{op}" '
                        f'message="tns:IWcf_{op}_InputMessage" xmlns:wsaw="http://www.w3.org/2006/05/addressing/wsdl"/>'
                        f'<wsdl:output message="tns:IWcf_{op}_OutputMessage"/></wsdl:operation>')
        bind_ops.append(f'    <wsdl:operation name="{op}"><soap12:operation soapAction="{WCF_NS}/'
                        f'IWcfDianCustomerServices/{op}" style="document"/><wsdl:input><soap12:body use="literal"/>'
                        f'</wsdl:input><wsdl:output><soap12:body use="literal"/></wsdl:output></wsdl:operation>')
    return WSDL.format(tag=TAG, ns=WCF_NS, elements="\n".join(elements), messages="\n".join(messages),
                       port_ops="\n".join(port_ops), bind_ops="\n".join(bind_ops), location=location)
