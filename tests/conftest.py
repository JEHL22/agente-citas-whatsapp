"""Preparación común: sin red, base temporal por prueba y reloj fijo.

El reloj va fijo (martes 9 de marzo de 2027, 10:00 en Lima) para que el resultado no
dependa del día ni de la hora en que se corran las pruebas.
"""

import os

# Antes de importar el agente: gana sobre cualquier .env que tenga quien las corre.
os.environ.update(
    LLM_PROVEEDOR="gemini", LLM_MODELO="", LLM_BASE_URL="", GEMINI_API_KEY="",
    NEGOCIO="fisio-nube-azul", AGENDA_BACKEND="local", GRAPH_API_VERSION="v26.0",
    WHATSAPP_TOKEN="token-de-prueba", WHATSAPP_PHONE_NUMBER_ID="123",
    WHATSAPP_APP_SECRET="secreto-de-prueba", WEBHOOK_VERIFY_TOKEN="verificacion-de-prueba",
)

from datetime import date, datetime  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

from agente import agenda, almacen, config, conversaciones, negocio, proveedor, whatsapp  # noqa: E402

TEL = "51900000001"
OTRO = "51900000002"
MIERCOLES, JUEVES, SABADO, DOMINGO = (date(2027, 3, d) for d in (10, 11, 13, 14))
FISICA = "Terapia física"


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    def sin_red(*a, **k):
        raise AssertionError("Una prueba intentó salir a la red")

    monkeypatch.setattr(httpx, "post", sin_red)
    monkeypatch.setattr(config, "DIR_DATOS", tmp_path)
    monkeypatch.setattr(
        negocio.Negocio, "ahora", lambda self: datetime(2027, 3, 9, 10, 0, tzinfo=self.tz)
    )
    conversaciones.reiniciar()
    agenda.usar_backend(None)
    proveedor.usar_cliente(None)
    yield
    agenda.usar_backend(None)
    proveedor.usar_cliente(None)
    almacen.cerrar_todo()


@pytest.fixture
def neg():
    return negocio.cargar("fisio-nube-azul")


@pytest.fixture
def enviados(monkeypatch):
    """Lo que habría salido hacia Meta."""
    cargas = []
    monkeypatch.setattr(whatsapp, "_enviar", lambda c: cargas.append(c) or {"ok": True})
    return cargas


@pytest.fixture
def modelo_demo(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVEEDOR", "demo")
