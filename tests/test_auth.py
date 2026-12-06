"""Contraseña de la interfaz y la API: el servicio SOAP y /health quedan abiertos."""
import base64

import pytest

from sandbox import auth
from sandbox.app import create_app
from tests.conftest import soap

CLAVE = "clave-de-prueba"


@pytest.fixture()
def locked(monkeypatch):
    monkeypatch.setenv("SANDBOX_PASSWORD", CLAVE)
    return create_app(":memory:").test_client()


def basic(password, user="cualquiera"):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_without_password_everything_is_open(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/credentials").status_code == 200
    assert client.get("/login").status_code == 302                      # no hay nada a qué entrar


def test_ui_redirects_to_login_and_keeps_the_destination(locked):
    r = locked.get("/documents?kind=invoice")
    assert r.status_code == 302 and r.headers["Location"].startswith("/login?next=/documents")
    page = locked.get("/login").get_data(as_text=True)
    assert "Contraseña" in page and "Resumen" not in page                # sin menú hasta entrar


@pytest.mark.parametrize("path", ["/", "/connect", "/settings", "/readiness", "/documents", "/connect/certificate.p12"])
def test_every_screen_is_protected(locked, path):
    assert locked.get(path).status_code == 302


def test_api_answers_401_with_basic_challenge(locked):
    r = locked.get("/api/credentials")
    assert r.status_code == 401 and "Basic" in r.headers["WWW-Authenticate"]
    assert locked.post("/api/ranges/request", json={}).status_code == 401
    assert locked.post("/reset").status_code == 302                      # tampoco se puede borrar sin entrar


def test_soap_and_health_stay_open(locked):
    assert locked.get("/health").status_code == 200
    assert locked.get("/WcfDianCustomerServices.svc?wsdl").status_code == 200
    assert locked.get("/prod/WcfDianCustomerServices.svc?wsdl").status_code == 200
    r = locked.post("/WcfDianCustomerServices.svc", data=soap("GetNumberingRange", accountCode="1", accountCodeT="1", softwareCode="x"),
                    headers={"Content-Type": "application/soap+xml"})
    assert r.status_code not in (302, 401)          # el SOAP no pide la contraseña de la pantalla (sin seguridad SOAP responde su propia falla, 500)


def test_login_with_the_password_opens_the_session(locked):
    bad = locked.post("/login", data={"password": "otra"})
    assert bad.status_code == 401 and "incorrecta" in bad.get_data(as_text=True)
    assert locked.get("/").status_code == 302
    ok = locked.post("/login", data={"password": CLAVE, "next": "/connect"})
    assert ok.status_code == 302 and ok.headers["Location"] == "/connect"
    assert locked.get("/connect").status_code == 200
    assert locked.get("/api/credentials").status_code == 200             # la sesión sirve también para la API
    assert "Salir" in locked.get("/").get_data(as_text=True)
    locked.get("/logout")
    assert locked.get("/").status_code == 302


def test_basic_auth_for_api_clients(locked):
    assert locked.get("/api/credentials", headers=basic(CLAVE)).status_code == 200
    assert locked.get("/api/credentials", headers=basic("mal")).status_code == 401


@pytest.mark.parametrize("target", ["https://otro.sitio/", "//otro.sitio", "javascript:alert(1)", "\\\\otro", ""])
def test_login_never_redirects_outside(locked, target):
    r = locked.post("/login", data={"password": CLAVE, "next": target})
    assert r.headers["Location"] == "/"
    assert auth.safe_next("/documents?x=1") == "/documents?x=1"


def test_five_failures_lock_the_address(locked):
    for _ in range(auth.MAX_FAILS):
        assert locked.post("/login", data={"password": "mal"}).status_code == 401
    r = locked.post("/login", data={"password": CLAVE})                  # ni la correcta entra mientras dura el bloqueo
    assert r.status_code == 429 and "Demasiados" in r.get_data(as_text=True)
    assert locked.get("/api/credentials", headers=basic(CLAVE)).status_code == 401


def test_a_good_login_clears_the_failures(locked):
    for _ in range(auth.MAX_FAILS - 1):
        locked.post("/login", data={"password": "mal"})
    assert locked.post("/login", data={"password": CLAVE}).status_code == 302
    locked.get("/logout")
    for _ in range(auth.MAX_FAILS - 1):
        assert locked.post("/login", data={"password": "mal"}).status_code == 401


def test_public_url_is_what_the_screens_and_the_api_advertise(monkeypatch):
    monkeypatch.setenv("SANDBOX_PUBLIC_URL", "http://dian-sandbox:8099/")
    c = create_app(":memory:").test_client()
    cred = c.get("/api/credentials").get_json()
    assert cred["soap_url"] == "http://dian-sandbox:8099/WcfDianCustomerServices.svc"
    assert cred["soap_url_production"] == "http://dian-sandbox:8099/prod/WcfDianCustomerServices.svc"
    assert "http://dian-sandbox:8099/WcfDianCustomerServices.svc" in c.get("/connect").get_data(as_text=True)
