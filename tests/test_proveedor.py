import json
from types import SimpleNamespace as Obj

import pytest
from conftest import FISICA, MIERCOLES, TEL

from agente import agenda, config, conversaciones, proveedor
from agente.cerebro import MAX_VUELTAS, responder


class ModeloGuionado:
    """Devuelve respuestas escritas de antemano y guarda lo que recibió."""

    def __init__(self, *respuestas):
        self.respuestas, self.recibido = list(respuestas), []
        self.chat = Obj(completions=Obj(create=self._crear))

    def _crear(self, **kw):
        self.recibido.append(json.loads(json.dumps(kw)))
        r = self.respuestas.pop(0)
        if isinstance(r, str):
            m = Obj(content=r, tool_calls=None)
        else:
            m = Obj(content=None, tool_calls=[Obj(id="t1", function=Obj(name=r[0], arguments=r[1]), extra_content=None)])
        return Obj(choices=[Obj(message=m)])


def test_consulta_agenda_y_confirma(neg):
    pedido = json.dumps({"fecha": MIERCOLES.isoformat(), "hora": "09:00", "nombre_cliente": "Valeria", "servicio": FISICA})
    modelo = ModeloGuionado(("agendar_cita", pedido), "Listo, quedó su cita.")
    proveedor.usar_cliente(modelo)
    texto, efectos = responder(neg, conversaciones.obtener(neg.slug, TEL), "mañana a las 9")
    assert texto == "Listo, quedó su cita." and len(efectos.citas_creadas) == 1
    assert len(agenda.citas_de(neg, TEL)) == 1
    assert json.loads(modelo.recibido[1]["messages"][-1]["content"])["ok"] is True


def test_argumentos_rotos_no_tumban_la_conversacion(neg):
    proveedor.usar_cliente(ModeloGuionado(("agendar_cita", "{fecha: "), "¿Para qué día?"))
    texto, efectos = responder(neg, conversaciones.obtener(neg.slug, TEL), "una cita")
    assert texto == "¿Para qué día?" and not efectos.citas_creadas


def test_un_modelo_en_bucle_termina_en_una_persona(neg):
    proveedor.usar_cliente(ModeloGuionado(*[("mis_citas", "{}")] * MAX_VUELTAS))
    _, efectos = responder(neg, conversaciones.obtener(neg.slug, TEL), "mi cita")
    assert efectos.derivar and efectos.motivo_handoff == "falla_tecnica"


def test_cambiar_de_proveedor_es_solo_configuracion(monkeypatch):
    assert proveedor.perfil().modelo == "gemini-3.1-flash-lite"
    monkeypatch.setattr(config, "LLM_PROVEEDOR", "deepseek")
    assert proveedor.perfil().base_url == "https://api.deepseek.com/v1"
    monkeypatch.setattr(config, "LLM_PROVEEDOR", "inventado")
    with pytest.raises(ValueError, match="no existe"):
        proveedor.perfil()


def test_sin_clave_lo_dice_claro():
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        proveedor.cliente()


def test_openai_recibe_sus_parametros_propios(monkeypatch):
    monkeypatch.setattr(config, "LLM_PROVEEDOR", "openai")
    modelo = ModeloGuionado("ok")
    proveedor.usar_cliente(modelo)
    proveedor.responder("s", [], [], 100)
    kw = modelo.recibido[0]
    assert kw["max_completion_tokens"] == 100 and kw["reasoning_effort"] == "none"
    assert "max_tokens" not in kw and "temperature" not in kw


def test_conserva_la_firma_de_pensamiento_de_gemini():
    """Gemini responde error 400 si no se le devuelve la firma de cada llamada."""
    def mensaje(extra):
        return Obj(content=None, tool_calls=[Obj(id="1", function=Obj(name="mis_citas", arguments="{}"), extra_content=extra)])

    firma = {"google": {"thought_signature": "FIRMA"}}
    assert proveedor.a_dict(mensaje(firma))["tool_calls"][0]["extra_content"] == firma
    assert "extra_content" not in proveedor.a_dict(mensaje(None))["tool_calls"][0]
