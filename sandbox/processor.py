"""Procesa un XML recibido: lo lee, aplica las reglas y lo guarda con su resultado."""
from __future__ import annotations

from . import cnx_nomina
from . import habilitacion as hab
from . import ubl
from .official import files, transport
from .store import Store, now_iso


class Processor:
    def __init__(self, store: Store):
        self.store = store

    def _ctx(self, env: str | None = None) -> dict:
        return {
            "settings": self.store.settings(),
            "ranges": self.store.ranges(),
            "accepted_by_number": self.store.accepted_by_number,
            "accepted_by_uuid": self.store.accepted_by_uuid,
            "has_event": self.store.has_accepted_event,
            "endpoint_env": env,                         # servicio al que llegó el documento (None = subida manual)
            "habilitado": self.habilitado,
        }

    def process(self, xml: bytes, file_name: str = "", zip_key: str = "", test_set_id: str = "",
                via: str = "upload", env: str | None = None, zip_name: str = "") -> dict:
        settings = self.store.settings()
        official = settings.get("official_rules", "0") in ("1", "true", "on")
        pre = transport.check_package(xml) if official else []
        parsed, root, findings = ubl.parse(xml)
        findings = pre + findings
        extra: dict = {}
        if parsed is not None:
            more, extra = ubl.validate(parsed, root, self._ctx(env))
            findings += more
            if parsed.kind in ("payroll", "payroll_adjustment"):      # exigencias propias (CNX): no dependen de «official_rules»
                more, extra["cnx"] = cnx_nomina.check(parsed, root, xml, self.store.accepted_payroll(parsed.issuer_nit))
                findings += more
            if official and via != "upload":              # la subida manual no tiene nombre de archivo ni ZIP que revisar
                findings += files.xml_name_findings(                    # en el documento soporte emite el adquirente, no el vendedor
                    file_name, parsed.kind, parsed.customer_id if parsed.kind in hab.SUPPORT_KINDS else parsed.issuer_nit)
                if zip_name:
                    findings += files.zip_name_findings(zip_name)
        accepted = ubl.is_accepted(findings)
        pdict = parsed.as_dict() if parsed else {}
        pdict["extra"] = {**pdict.get("extra", {}), **extra}
        doc = {
            "track_id": zip_key or (parsed.uuid if parsed else ""),
            "zip_key": zip_key,
            "file_name": file_name,
            "test_set_id": test_set_id,
            "via": via,
            "kind": parsed.kind if parsed else "unknown",
            "number": parsed.number if parsed else "",
            "uuid": parsed.uuid if parsed else "",
            "issuer_nit": parsed.issuer_nit if parsed else "",
            "customer_id": parsed.customer_id if parsed else "",
            "payable": parsed.payable if parsed else "",
            "issue_date": parsed.issue_date if parsed else "",
            "status_code": "00" if accepted else "99",
            "is_valid": 1 if accepted else 0,
            "findings": [f.as_dict() for f in findings],
            "parsed": pdict,
            "xml": xml,
        }
        doc_id = self.store.add_document(doc)
        if accepted and via == "SendTestSetAsync" and parsed is not None:
            self._update_habilitation(hab.MODE_OF_KIND.get(parsed.kind))
        return self.store.document(doc_id)

    # --------------------------------------------------------- set de pruebas y habilitación
    def mode_progress(self, mode: str) -> dict:
        """Avance del set de pruebas de un modo, con su software y su estado (registrado, en pruebas, habilitado)."""
        s = self.store.settings()
        software_id, _pin, test_set_id = hab.creds(s, mode)
        counts = self.store.counts(test_set_id or None)
        rows = [{"kind": k, "label": ubl.KIND_LABELS[k], "have": counts.get(k, 0), "need": n, "done": counts.get(k, 0) >= n}
                for k, n in hab.needs(s, mode)]
        complete = all(r["done"] for r in rows)
        if s.get(f"hab_{mode}") or not rows:             # sin documentos exigidos el modo no necesita set
            state = "habilitado"
        else:
            state = "en_pruebas" if any(r["have"] for r in rows) else "registrado"
        return {"mode": mode, "label": hab.MODE_LABELS[mode], "rows": rows, "complete": complete, "state": state,
                "habilitated_at": s.get(f"hab_{mode}", ""), "software_id": software_id, "test_set_id": test_set_id}

    def set_progress(self) -> dict:
        modes = {m: self.mode_progress(m) for m in hab.MODES}
        return {"rows": [{**r, "mode": m} for m in hab.MODES for r in modes[m]["rows"]],
                "complete": all(p["complete"] for p in modes.values()), "modes": modes}

    def habilitado(self, mode: str) -> bool:
        return self.mode_progress(mode)["state"] == "habilitado"

    def _update_habilitation(self, mode: str | None):
        """Al completarse el set de un modo queda habilitado (se guarda la fecha); no se pierde aunque luego lleguen más envíos."""
        if mode and self.store.settings().get(f"hab_{mode}") == "" and (p := self.mode_progress(mode))["rows"] and p["complete"]:
            self.store.set_settings({f"hab_{mode}": now_iso()})

    # --------------------------------------------------------- numeración de producción
    def request_production_range(self, kind: str, prefix: str, from_number, to_number) -> tuple[dict | None, list[str]]:
        """Simula «Solicitar numeración»: la DIAN autoriza el rango (resolución, vigencia, clave técnica) si el modo está habilitado.
        El rango queda sin asociar: hay que asociarlo al software (``associate_range``) antes de poder usarlo."""
        if kind not in hab.RANGE_KINDS:
            return None, [f"Tipo de numeración desconocido: {kind}."]
        mode = "invoice" if kind == "invoice" else "support"
        if not self.habilitado(mode):
            return None, [f"Para solicitar numeración de producción el software de {hab.MODE_LABELS[mode]} debe estar habilitado."]
        rng = hab.new_production_range(kind, prefix or "", from_number or 0, to_number or 0)
        errors = hab.range_errors(rng)
        if errors:
            return None, errors
        overlap = [r for r in self.store.ranges() if r["environment"] == "1" and r["kind"] == kind and r["prefix"] == rng["prefix"]
                   and not (rng["to_number"] < r["from_number"] or rng["from_number"] > r["to_number"])]
        if overlap:
            return None, [f"El prefijo {rng['prefix']} ya tiene un rango de producción que se cruza con ese."]
        rng["id"] = self.store.add_range(rng)
        return rng, []

    def associate_range(self, range_id: int) -> list[str]:
        """Simula «Asociar prefijos»: deja el rango a disposición del software (también de GetNumberingRange)."""
        rng = self.store.range(range_id)
        if not rng:
            return ["No existe ese rango."]
        errors = hab.range_errors({**rng, "associated": 1}, lambda kind: self.habilitado("invoice" if kind == "invoice" else "support"))
        if not errors:
            self.store.associate_range(range_id)
        return errors

    # --------------------------------------------------------- lista de preparación
    def readiness(self) -> list[dict]:
        """Lista de verificación de lo que el simulador ya vio de tu software. 'required' = pide el set de pruebas."""
        progress = self.set_progress()
        ops = self.store.ops_seen()
        docs = self.store.documents(limit=500)
        accepted = [d for d in docs if d["is_valid"]]
        checks: list[dict] = []

        def add(key, title, ok, required, detail=""):
            checks.append({"key": key, "title": title, "ok": bool(ok), "required": required, "detail": detail})

        for r in progress["rows"]:
            add(f"set_{r['kind']}", f"{r['label']}: {r['need']} aceptada(s) en el set de pruebas", r["done"], True,
                f"{r['have']} de {r['need']}")
        strict = hab.is_strict(self.store.settings())
        if strict:
            for m, pm in progress["modes"].items():
                add(f"hab_{m}", f"{pm['label']}: software habilitado", pm["state"] == "habilitado", True,
                    pm["habilitated_at"] or {"registrado": "Registrado, sin documentos de prueba", "en_pruebas": "En pruebas",
                                             "habilitado": "No se exige set"}[pm["state"]])
            prod = [r for r in self.store.ranges() if r["environment"] == "1" and r["associated"]]
            add("production_numbering", "Numeración de producción autorizada y asociada al software", bool(prod), False,
                ", ".join(sorted({r["prefix"] for r in prod})))
        add("send_test_set", "El software envía con SendTestSetAsync y el TestSetId", ops.get("SendTestSetAsync", 0) > 0,
            True)
        add("status", "El software consulta el resultado (GetStatusZip o GetStatus)",
            ops.get("GetStatusZip", 0) + ops.get("GetStatus", 0) > 0, True,
            "La DIAN responde de forma asíncrona: hay que consultar el estado antes de generar notas.")
        certs = [d["parsed"].get("extra", {}).get("certificate") for d in accepted]
        add("signed", "Los documentos aceptados vienen firmados con un certificado vigente",
            any(c for c in certs), True)
        # reenvío corregido: un número rechazado que luego se aceptó
        rejected_numbers = {d["number"] for d in docs if not d["is_valid"] and d["number"]}
        resent = [n for n in rejected_numbers if any(d["number"] == n and d["is_valid"] for d in docs)]
        add("resend", "Manejo de rechazos: un documento rechazado se corrigió y se reenvió con el mismo número",
            bool(resent), False, ", ".join(sorted(resent)[:5]))
        recent = docs[:10]
        rate = (sum(1 for d in recent if d["is_valid"]) / len(recent)) if recent else 0
        add("rate", "Tasa de aceptación de los últimos envíos ≥ 80 %", bool(recent) and rate >= 0.8, False,
            f"{round(rate * 100)} % de {len(recent)}")
        add("numbering", "El software consulta los rangos de numeración (GetNumberingRange)",
            ops.get("GetNumberingRange", 0) > 0, False)
        add("wsdl", "El software descarga el WSDL", ops.get("WSDL", 0) > 0, False)
        kinds = {d["kind"] for d in accepted}
        add("support", "Documento soporte aceptado", "support_document" in kinds, False)
        add("payroll", "Nómina electrónica aceptada", "payroll" in kinds, False)
        add("event", "Evento RADIAN aceptado (acuse, recibo, aceptación)", "event" in kinds, False)
        return checks
