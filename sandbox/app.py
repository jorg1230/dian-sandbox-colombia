"""Aplicación Flask: servicio SOAP simulado + interfaz gráfica.  SOLO PARA DESARROLLO."""
from __future__ import annotations

import io
import json
import os
import zipfile

from flask import (Flask, Response, abort, flash, jsonify, redirect, render_template, request, send_file,
                   url_for)
from lxml import etree

from . import BANNER, TAG, __version__
from . import auth
from . import habilitacion as hab
from .creds import issuer_vat
from .official import wss
from .pki import generate_p12
from .processor import Processor
from .soap import DianService, build_wsdl, fault
from .store import Store
from .ubl import EVENT_CODES, KIND_LABELS

SOAP_PATH = "/WcfDianCustomerServices.svc"                 # servicio de habilitación (ambiente 2)
SOAP_PATH_PROD = "/prod" + SOAP_PATH                        # servicio de producción (ambiente 1)
# Casillas de la pantalla Configuración: las que el formulario no envía se guardan apagadas, así que todas deben mostrarse allí.
SETTINGS_FLAGS = ("verify_signature", "verify_cufe", "verify_totals", "allow_external_references",
                  "require_environment_2", "dian_filter", "strict_habilitation", "official_rules", "official_wss")


import re as _re


def _worker_name(xml) -> str:
    """Nombre del trabajador (solo para mostrarlo) a partir del XML de nómina individual."""
    if isinstance(xml, bytes):
        xml = xml.decode("utf-8", "ignore")
    m = _re.search(r"<Trabajador\b([^>]*)>", xml or "")
    if not m:
        return ""
    attrs = dict(_re.findall(r'(\w+)="([^"]*)"', m.group(1)))
    return " ".join(filter(None, [attrs.get("PrimerNombre"), attrs.get("OtrosNombres"),
                                  attrs.get("PrimerApellido"), attrs.get("SegundoApellido")]))


def create_app(data_dir: str | None = None) -> Flask:
    data_dir = data_dir or os.environ.get("SANDBOX_DATA_DIR", os.path.join(os.getcwd(), "data"))
    if data_dir != ":memory:":
        os.makedirs(data_dir, exist_ok=True)
    app = Flask(__name__)
    if os.environ.get("SANDBOX_BEHIND_PROXY") == "1":       # detrás de un proxy propio (TLS): la dirección y el esquema reales
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    app.secret_key = os.environ.get("SANDBOX_SECRET", "sandbox-solo-desarrollo")
    auth.register(app)
    public_url = os.environ.get("SANDBOX_PUBLIC_URL", "").rstrip("/")     # URL que debe usar el software (p. ej. la interna de Docker)

    def base_url() -> str:
        return public_url or request.host_url.rstrip("/")
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024
    store = Store(os.path.join(data_dir, "sandbox.db") if data_dir != ":memory:" else ":memory:")
    processor = Processor(store)
    service = DianService(processor)
    app.extensions["sandbox"] = {"store": store, "processor": processor, "service": service, "data_dir": data_dir}

    @app.context_processor
    def inject():
        return {"BANNER": BANNER, "TAG": TAG, "VERSION": __version__, "KIND_LABELS": KIND_LABELS,
                "soap_url": base_url() + SOAP_PATH,
                "soap_url_prod": base_url() + SOAP_PATH_PROD,
                "MODES": hab.MODES, "MODE_LABELS": hab.MODE_LABELS, "RANGE_KINDS": hab.RANGE_KINDS,
                "ENV_LABELS": hab.ENV_LABELS}

    @app.after_request
    def mark(resp):
        resp.headers["X-Sandbox"] = "dian-sandbox-colombia; solo desarrollo; no oficial"
        return resp

    # -------------------------------------------------------------------- SOAP
    def soap_view(env):
        path = SOAP_PATH if env == "2" else SOAP_PATH_PROD

        def view():
            if request.method == "GET":
                if "wsdl" in request.args:
                    store.log_op("WSDL")
                    return Response(build_wsdl(request.host_url.rstrip("/") + path), mimetype="text/xml; charset=utf-8")
                return Response(f"{TAG} Servicio SOAP simulado de la DIAN ({hab.ENV_LABELS[env]}). "
                                "Agrega ?wsdl para ver el contrato.\n", mimetype="text/plain; charset=utf-8")
            if store.settings().get("official_wss", "0") in ("1", "true", "on"):
                try:
                    wss.verify(request.get_data(), request.headers.get("Content-Type", ""), request.path)
                except wss.SecurityFault as exc:
                    store.log_op("SecurityFault")
                    return Response(fault(exc.reason, exc.code), status=500, mimetype="application/soap+xml; charset=utf-8")
            body, status = service.handle(request.get_data(), request.headers.get("SOAPAction", ""), env)
            return Response(body, status=status, mimetype="application/soap+xml; charset=utf-8")
        return view

    app.add_url_rule(SOAP_PATH, "soap", soap_view("2"), methods=["GET", "POST"])
    app.add_url_rule(SOAP_PATH_PROD, "soap_prod", soap_view("1"), methods=["GET", "POST"])

    # ---------------------------------------------------------------------- UI
    @app.route("/")
    def dashboard():
        return render_template("dashboard.html", progress=processor.set_progress(), totals=store.totals(),
                               docs=store.documents(limit=10), settings=store.settings())

    @app.route("/readiness")
    def readiness():
        return render_template("readiness.html", checks=processor.readiness(), progress=processor.set_progress())

    @app.route("/rules")
    def rules():
        from . import cnx_nomina, dian_rules
        grouped: dict = {}
        for code, (family, severity, desc, ref) in sorted({**dian_rules.RULES, **cnx_nomina.CATALOG}.items()):
            grouped.setdefault(family, []).append((code, severity, desc, ref))
        return render_template("rules.html", grouped=grouped)

    @app.route("/api/readiness")
    def api_readiness():
        return jsonify({"checks": processor.readiness(), "progress": processor.set_progress()})

    @app.route("/documents")
    def documents():
        kind, status, q = request.args.get("kind", ""), request.args.get("status", ""), request.args.get("q", "")
        docs = store.documents(limit=2000, kind=kind, status=status, q=q)
        for d in docs:                       # nómina: nombre del trabajador, tomado del XML recibido
            if d.get("kind") == "payroll":
                d["worker"] = _worker_name(d.get("xml") or "")
        return render_template("documents.html", docs=docs, kind=kind, status=status, q=q)

    @app.route("/documents/<int:doc_id>")
    def document(doc_id):
        doc = store.document(doc_id)
        if not doc:
            abort(404)
        try:
            pretty = etree.tostring(etree.fromstring(doc["xml"]), pretty_print=True).decode("utf-8")
        except Exception:
            pretty = (doc["xml"] or b"").decode("utf-8", "replace")
        return render_template("document.html", doc=doc, pretty=pretty, event_codes=EVENT_CODES)

    @app.route("/documents/<int:doc_id>/xml")
    def document_xml(doc_id):
        doc = store.document(doc_id)
        if not doc:
            abort(404)
        return Response(doc["xml"], mimetype="application/xml",
                        headers={"Content-Disposition": f"attachment; filename={doc['file_name'] or doc_id}.xml"})

    @app.route("/upload", methods=["GET", "POST"])
    def upload():
        if request.method == "POST":
            files = request.files.getlist("files")
            last = None
            for f in files:
                raw = f.read()
                if not raw:
                    continue
                if f.filename.lower().endswith(".zip"):
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        for info in zf.infolist():
                            if info.filename.lower().endswith(".xml"):
                                last = processor.process(zf.read(info), info.filename, "", "", "upload")
                else:
                    last = processor.process(raw, f.filename, "", "", "upload")
            if last:
                return redirect(url_for("document", doc_id=last["id"]))
            flash("No se recibió ningún archivo.")
        return render_template("upload.html")

    @app.route("/connect")
    def connect():
        s = store.settings()
        return render_template("connect.html", s=s, vat=issuer_vat(s), ranges=store.ranges(), progress=processor.set_progress(),
                               creds=hab.creds)

    @app.route("/connect/certificate.p12")
    def certificate():
        s = store.settings()
        path = os.path.join(data_dir, "sandbox_cert.p12") if data_dir != ":memory:" else None
        if path and os.path.exists(path):
            raw = open(path, "rb").read()
        else:
            raw, info = generate_p12(s["issuer_nit"], s.get("issuer_name", "SANDBOX"), s["cert_password"])
            if path:
                open(path, "wb").write(raw)
                open(path + ".json", "w").write(json.dumps(info))
        return send_file(io.BytesIO(raw), mimetype="application/x-pkcs12", as_attachment=True,
                         download_name="certificado_PRUEBA_sandbox.p12")

    @app.route("/settings", methods=["GET", "POST"])
    def settings():
        if request.method == "POST":
            f = request.form
            ranges = []
            for i in range(0, 40):
                if f.get(f"r_prefix_{i}") is None:
                    break
                if f.get(f"r_prefix_{i}", "").strip() or f.get(f"r_from_{i}", "").strip():
                    ranges.append({"kind": f.get(f"r_kind_{i}", "invoice"), "environment": f.get(f"r_env_{i}", "2"),
                                   "associated": 1 if f.get(f"r_assoc_{i}") else 0,
                                   "resolution": f.get(f"r_resolution_{i}", "").strip(), "prefix": f.get(f"r_prefix_{i}", "").strip(),
                                   "from_number": f.get(f"r_from_{i}") or 0, "to_number": f.get(f"r_to_{i}") or 0,
                                   "valid_from": f.get(f"r_vfrom_{i}", ""), "valid_to": f.get(f"r_vto_{i}", ""),
                                   "technical_key": f.get(f"r_key_{i}", "").strip()})
            mode_of_range = lambda kind: "invoice" if kind == "invoice" else "support"      # noqa: E731
            problems = [f"Rango {r['prefix'] or i + 1}: {e}" for i, r in enumerate(ranges)
                        for e in hab.range_errors(r, lambda kind: processor.habilitado(mode_of_range(kind)))]
            if problems:                      # nada se guarda hasta que los rangos sean válidos
                for e in problems:
                    flash(e)
                return redirect(url_for("settings"))
            values = {k: f[k].strip() for k in (
                "software_id", "software_pin", "test_set_id", "technical_key", "issuer_nit", "issuer_name", "provider_nit",
                "cert_password", "uvt_value", "max_age_days",
                "support_software_id", "support_software_pin", "support_test_set_id",
                "payroll_software_id", "payroll_software_pin", "payroll_test_set_id",
                "need_invoices", "need_credit_notes", "need_debit_notes", "need_support_documents", "need_support_adjustments",
                "need_payrolls", "need_payroll_adjustments") if k in f}
            for flag in SETTINGS_FLAGS:
                values[flag] = "1" if f.get(flag) else "0"
            store.set_settings(values)
            store.replace_ranges(ranges)
            cert = os.path.join(data_dir, "sandbox_cert.p12")
            if data_dir != ":memory:" and os.path.exists(cert):
                os.remove(cert)  # se regenera con el nuevo NIT/contraseña
            flash("Configuración guardada.")
            return redirect(url_for("settings"))
        rngs = store.ranges() + [{"kind": "invoice", "environment": "2", "associated": 1, "resolution": "", "prefix": "",
                                  "from_number": "", "to_number": "", "valid_from": "", "valid_to": "", "technical_key": ""}]
        return render_template("settings.html", s=store.settings(), ranges=rngs, progress=processor.set_progress())

    @app.route("/ranges/request", methods=["POST"])
    def ranges_request():
        f = request.form
        rng, errors = processor.request_production_range(f.get("kind", "invoice"), f.get("prefix", ""), f.get("from_number"),
                                                         f.get("to_number"))
        for e in errors:
            flash(e)
        if rng:
            flash(f"Numeración autorizada: resolución {rng['resolution']}, prefijo {rng['prefix']}. Falta asociar el prefijo al software.")
        return redirect(url_for("settings"))

    @app.route("/ranges/<int:range_id>/associate", methods=["POST"])
    def ranges_associate(range_id):
        errors = processor.associate_range(range_id)
        for e in errors:
            flash(e)
        if not errors:
            flash("Prefijo asociado al software: ya se puede usar en producción.")
        return redirect(url_for("settings"))

    @app.route("/settings/align-samples", methods=["POST"])
    def align_samples():
        """Ajusta credenciales y rango a los de los documentos de samples/ (firmados con datos fijos)."""
        meta_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples", "meta.json")
        if not os.path.exists(meta_path):
            flash("No se encontró samples/meta.json.")
            return redirect(url_for("settings"))
        meta = json.load(open(meta_path, encoding="utf8"))
        store.set_settings({"software_id": meta["software_id"], "software_pin": meta["pin"],
                            "technical_key": meta["technical_key"], "issuer_nit": meta["issuer_nit"]})
        flash("Configuración ajustada a los documentos de muestra (samples/).")
        return redirect(url_for("settings"))

    @app.route("/reset", methods=["POST"])
    def reset():
        store.reset_documents()
        flash("Documentos borrados. Las credenciales y rangos se conservan.")
        return redirect(url_for("dashboard"))

    # --------------------------------------------------------------------- API
    @app.route("/api/credentials")
    def api_credentials():
        s = store.settings()
        software = {m: dict(zip(("software_id", "software_pin", "test_set_id"), hab.creds(s, m)), label=hab.MODE_LABELS[m])
                    for m in hab.MODES}
        return jsonify({
            "aviso": TAG + " credenciales ficticias generadas por el simulador",
            "soap_url": base_url() + SOAP_PATH,
            "soap_url_production": base_url() + SOAP_PATH_PROD,
            "wsdl_url": base_url() + SOAP_PATH + "?wsdl",
            "strict_habilitation": hab.is_strict(s),
            "software": software,
            "habilitation": {m: {"state": p["state"], "habilitated_at": p["habilitated_at"]}
                             for m, p in processor.set_progress()["modes"].items()},
            "issuer_nit": s["issuer_nit"], "issuer_dv": issuer_vat(s).split("-")[-1],
            "issuer_name": s["issuer_name"], "software_id": s["software_id"], "software_pin": s["software_pin"],
            "test_set_id": s["test_set_id"], "technical_key": s["technical_key"],
            "numbering_ranges": store.ranges(),
            "certificate_url": base_url() + "/connect/certificate.p12",
            "certificate_password": s["cert_password"],
            "test_set_requirements": {"invoices": s["need_invoices"], "credit_notes": s["need_credit_notes"],
                                      "debit_notes": s["need_debit_notes"], "support_documents": s["need_support_documents"],
                                      "support_adjustments": s["need_support_adjustments"], "payrolls": s["need_payrolls"],
                                      "payroll_adjustments": s["need_payroll_adjustments"]},
        })

    @app.route("/api/ranges/request", methods=["POST"])
    def api_ranges_request():
        body = request.get_json(silent=True) or {}
        rng, errors = processor.request_production_range(body.get("kind", "invoice"), body.get("prefix", ""),
                                                         body.get("from_number"), body.get("to_number"))
        if errors:
            return jsonify({"errors": errors}), 400
        return jsonify(rng), 201

    @app.route("/api/ranges/<int:range_id>/associate", methods=["POST"])
    def api_ranges_associate(range_id):
        errors = processor.associate_range(range_id)
        return (jsonify({"errors": errors}), 400) if errors else jsonify({"ok": True, "range": store.range(range_id)})

    @app.route("/api/documents")
    def api_documents():
        docs = store.documents(limit=int(request.args.get("limit", 100)), kind=request.args.get("kind", ""), q=request.args.get("q", ""),
                               status=request.args.get("status", ""))
        for d in docs:
            d.pop("xml", None)
        return jsonify(docs)

    @app.route("/api/progress")
    def api_progress():
        return jsonify(processor.set_progress())

    @app.route("/health")
    def health():
        return jsonify({"ok": True, "version": __version__, "aviso": TAG})

    return app


def main():
    host = os.environ.get("SANDBOX_HOST", "127.0.0.1")
    port = int(os.environ.get("SANDBOX_PORT", "8099"))
    app = create_app()
    if host not in ("127.0.0.1", "localhost", "::1") and not app.config["SANDBOX_AUTH"]:
        print("\n  AVISO: escucha fuera de este equipo sin contraseña. Defina SANDBOX_PASSWORD para proteger la interfaz y la API.")
    print(f"\n  {BANNER}\n  Servicio SOAP: http://{host}:{port}{SOAP_PATH}\n  Interfaz:      http://{host}:{port}/\n")
    app.run(host=host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
