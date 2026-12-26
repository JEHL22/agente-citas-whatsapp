"""Cuándo se pasa a una persona. Es la parte donde equivocarse sale más caro."""

import pytest
from conftest import TEL

from agente import almacen, conversaciones, derivacion, herramientas, proveedor, servidor
from agente.cerebro import MENSAJE_DE_FALLA, responder


class ModeloProhibido:
    """Revienta si alguien lo llama: demuestra que la regla actuó sin el modelo."""

    @property
    def chat(self):
        raise AssertionError("se llamó al modelo")


@pytest.mark.parametrize("texto, motivo", [
    ("Quiero hablar con una persona", "pide_persona"),
    ("¿Me puede comunicar con el encargado?", "pide_persona"),
    ("prefiero que me atienda alguien", "pide_persona"),
    ("no quiero hablar con un bot", "pide_persona"),
    ("Tengo DOLOR EN EL PECHO", "urgencia"),
    ("me duele el pecho", "urgencia"),
    ("Me duele mucho el pecho desde ayer", "urgencia"),
    ("no siento las piernas", "urgencia"),
    ("me golpeé la rodilla y no la puedo mover", "urgencia"),
    ("no puedo mover bien el brazo", "urgencia"),
    ("me caí y no me puedo mover", "urgencia"),
    ("me falta el aire, quiero hablar con alguien", "urgencia"),  # la urgencia manda
    ("¿Qué ejercicio hago para la espalda?", "tema_medico"),
])
def test_reglas_fijas_derivan_sin_llamar_al_modelo(neg, texto, motivo):
    proveedor.usar_cliente(ModeloProhibido())
    respuesta, efectos = responder(neg, conversaciones.obtener(neg.slug, TEL), texto)
    assert efectos.derivar and efectos.motivo_handoff == motivo
    assert texto in efectos.resumen_handoff and respuesta


@pytest.mark.parametrize("texto", [
    "Quiero una cita para otra persona", "¿Cuánto cuesta la terapia física?",
    "Tengo un dolor en la espalda, ¿tienen cita mañana?", "¿Atienden a personas mayores?",
    "No puedo mover mi cita del jueves, ¿verdad?", "Mi cita es mañana y no la puedo mover",
    "Me duele la rodilla, ¿tienen cita?",
])
def test_no_deriva_de_mas(neg, texto):
    assert derivacion.por_regla(neg, texto) is None


def test_en_una_urgencia_indica_a_donde_llamar(neg):
    assert "106" in derivacion.por_regla(neg, "no puedo respirar").respuesta


def test_el_modelo_tambien_puede_derivar(neg):
    e = herramientas.Efectos()
    herramientas.ejecutar(neg, "derivar_a_humano", {"motivo": "reclamo", "resumen": "Cobro doble"}, TEL, e)
    assert (e.derivar, e.motivo_handoff, e.resumen_handoff) == (True, "reclamo", "Cobro doble")
    herramientas.ejecutar(neg, "derivar_a_humano", {"motivo": "inventado", "resumen": "x"}, TEL, e)
    assert e.motivo_handoff == "otro"


def test_si_el_modelo_falla_se_deriva(neg):
    proveedor.usar_cliente(object())  # cualquier llamada revienta
    respuesta, efectos = responder(neg, conversaciones.obtener(neg.slug, TEL), "hola")
    assert respuesta == MENSAJE_DE_FALLA and efectos.motivo_handoff == "falla_tecnica"


def entrante(texto, i):
    return {"id": f"wamid.{i}", "telefono": TEL, "nombre_perfil": "Valeria", "texto": texto, "payload": ""}


def test_tras_derivar_el_bot_se_calla_y_el_caso_queda_anotado(neg, enviados):
    servidor.procesar(entrante("quiero hablar con una persona", 1))
    servidor.procesar(entrante("¿hola?", 2))
    assert len([c for c in enviados if c.get("type") == "text"]) == 1
    (caso,) = almacen.derivaciones_abiertas(neg.slug)
    assert caso["motivo"] == "pide_persona" and caso["nombre"] == "Valeria"
    assert caso["avisado"] == 0  # el teléfono del dueño es de relleno: no se le escribe


@pytest.mark.parametrize("meta_acepta", [True, False])
def test_el_caso_no_se_pierde_aunque_falle_el_aviso(neg, monkeypatch, enviados, meta_acepta):
    from agente import whatsapp

    monkeypatch.setattr(servidor.NEG, "telefono_dueno_handoff", "+51 900 000 009")
    monkeypatch.setattr(whatsapp, "enviar_plantilla", lambda *a, **k: {"ok": meta_acepta, "error": "x"})
    servidor.procesar(entrante("quiero hablar con una persona", 1))
    (caso,) = almacen.derivaciones_abiertas(neg.slug)
    assert caso["avisado"] == int(meta_acepta)


def test_al_devolver_el_chat_se_cierra_el_caso(neg, enviados):
    servidor.procesar(entrante("quiero hablar con una persona", 1))
    chat = conversaciones.obtener(neg.slug, TEL)
    assert chat.esta_mudo()
    chat.reactivar()
    almacen.cerrar_derivaciones(neg.slug, TEL)
    assert not chat.esta_mudo() and almacen.derivaciones_abiertas(neg.slug) == []
