"""Contraseña opcional para la interfaz y la API (variable ``SANDBOX_PASSWORD``).

Sin contraseña no cambia nada (uso local y pruebas). Con contraseña, la interfaz pide entrar y la API (``/api/*``) acepta la sesión o
HTTP Basic (cualquier usuario y esa contraseña). Quedan abiertos el servicio SOAP y ``/health``: el software contable que se conecta no
puede enviar una clave, igual que ante la DIAN. Tras 5 intentos fallidos desde una misma dirección se bloquea 10 minutos.
"""
from __future__ import annotations

import hmac
import os
import time
from datetime import timedelta

from flask import Response, jsonify, redirect, render_template, request, session, url_for

OPEN_ENDPOINTS = {"soap", "soap_prod", "health", "login", "static"}
MAX_FAILS, WINDOW = 5, 600


def safe_next(target: str | None) -> str:
    """Solo rutas internas: evita que el formulario redirija a otro sitio."""
    return target if target and target.startswith("/") and not target.startswith("//") and "\\" not in target else "/"


def register(app) -> None:
    password = os.environ.get("SANDBOX_PASSWORD", "")
    app.config["SANDBOX_AUTH"] = bool(password)
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"      # el navegador no manda la sesión en envíos desde otros sitios
    fails: dict[str, list[float]] = {}

    def attempt(candidate: str) -> bool | None:
        """True entra, False falla, None está bloqueado."""
        ip, now = request.remote_addr or "?", time.time()
        recent = [t for t in fails.get(ip, []) if now - t < WINDOW]
        fails[ip] = recent
        if len(recent) >= MAX_FAILS:
            return None
        if hmac.compare_digest(candidate.encode(), password.encode()):
            fails.pop(ip, None)
            return True
        recent.append(now)
        return False

    @app.context_processor
    def inject_auth():
        return {"auth_enabled": bool(password), "auth_locked": bool(password) and not session.get("auth")}

    @app.before_request
    def require_login():
        if not password or request.endpoint in OPEN_ENDPOINTS or session.get("auth"):
            return None
        basic = request.authorization
        if basic and basic.password is not None and attempt(basic.password):
            return None
        if request.path.startswith("/api/"):
            resp = jsonify({"error": "Se requiere contraseña (HTTP Basic con la clave del simulador)."})
            resp.status_code = 401
            resp.headers["WWW-Authenticate"] = 'Basic realm="dian-sandbox"'
            return resp
        return redirect(url_for("login", next=request.full_path.rstrip("?") if request.method == "GET" else "/"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not password or session.get("auth"):
            return redirect(safe_next(request.args.get("next")))
        error, status = "", 200
        if request.method == "POST":
            result = attempt(request.form.get("password", ""))
            if result:
                session.clear()
                session["auth"] = True
                session.permanent = True
                return redirect(safe_next(request.form.get("next")))
            error, status = ("Demasiados intentos fallidos: espere unos minutos." if result is None
                             else "Contraseña incorrecta."), (429 if result is None else 401)
        return render_template("login.html", error=error, next=safe_next(request.args.get("next"))), status

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login") if password else "/")
