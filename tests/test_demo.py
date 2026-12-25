"""El modo sin IA y el simulador: lo que abre alguien que llega sin claves."""

import asyncio

import pytest
from conftest import OTRO, TEL

from agente import agenda, config, conversaciones, whatsapp
from agente.cerebro import responder


@pytest.fixture
def decir(neg, modelo_demo):
    def _decir(*mensajes):
        chat = conversaciones.obtener(neg.slug, TEL)
        for m in mensajes:
            texto, _decir.efectos = responder(neg, chat, m)
        return texto

    return _decir


def test_agendar_mover_y_cancelar(neg, decir):
    assert "S/ 65" in decir("Hola, ¿cuánto cuesta la terapia física?")
    assert "12 pm, 3 pm o 5:30 pm" in decir("¿Tienen espacio el jueves en la tarde?")
    assert "nombre" in decir("El segundo")
    assert "jueves 11 de marzo a las 3 pm" in decir("Soy Valeria")
    assert "¿Cuál prefiere?" in decir("¿Puedo cambiarla para el viernes en la mañana?")
    assert "viernes 12 de marzo a las 9 am" in decir("la primera")
    assert len(agenda.citas_de(neg, TEL)) == 1
    assert "¿Confirma" in decir("mejor cancélela")
    assert "cancelé" in decir("sí")
    assert agenda.citas_de(neg, TEL) == []


def test_todo_en_un_mensaje(neg, decir):
    assert "nombre" in decir("Quiero una cita de masaje relajante mañana a las 4 pm")
    decir("Valeria Soto")
    (cita,) = agenda.citas_de(neg, TEL)
    assert (cita["fecha"], cita["hora"], cita["cliente"]) == ("2027-03-10", "16:00", "Valeria Soto")


def test_arrepentirse_de_cancelar(neg, decir):
    decir("cita de terapia física mañana a las 9:00", "Valeria", "quiero cancelar mi cita")
    assert "sigue en pie" in decir("no")
    assert len(agenda.citas_de(neg, TEL)) == 1


@pytest.mark.parametrize("texto, esperado", [
    ("¿Dónde quedan?", "Av. Ejemplo 123"), ("¿Aceptan Yape?", "Yape"),
    ("¿Cuál es su horario?", "Lun-Vie"), ("Hola", "asistente virtual"),
    ("¿Tienen espacio el domingo para terapia física?", "no atendemos"),
    ("quiero cancelar mi cita", "No encuentro citas"),
    ("quiero un masaje", "masaje descontracturante o masaje relajante"),
    ("masaje relajante", "¿Para qué día"), ("ok", "buen día"), ("👍", "buen día"),
])
def test_respuestas_con_datos_del_negocio(decir, texto, esperado):
    assert esperado in decir(texto)


@pytest.mark.parametrize("texto", [
    "¿Aceptan seguro EPS?", "¿Cuánto cuesta la acupuntura?", "Me cobraron de más y nadie responde",
    "La terapia me dejó peor",
])
def test_lo_que_no_sabe_lo_deriva(decir, texto):
    decir(texto)
    assert decir.efectos.derivar and texto in decir.efectos.resumen_handoff


@pytest.fixture
def sim(tmp_path, monkeypatch, modelo_demo):
    monkeypatch.setattr(whatsapp, "_enviar", whatsapp._enviar)  # que se restaure al final
    from simulador import app

    app.preparar(tmp_path)
    return app


def test_el_simulador_usa_el_webhook_real(sim, neg):
    def escribir(texto, payload=""):
        return asyncio.run(sim.mensaje(sim.Entrada(texto=texto, payload=payload)))

    for m in ("terapia física el jueves a las 3 pm", "Valeria"):
        s = escribir(m)
    assert [c for d in s["agenda"] for c in d["citas"] if c["propia"]][0]["hora"] == "15:00"
    assert s["pasos"][0]["herramienta"] == "agendar_cita"

    aviso = sim.recordatorio()["mensajes"][-1]
    assert [b["texto"] for b in aviso["botones"]] == ["Confirmar", "Reprogramar", "Cancelar"]
    s = escribir("Confirmar", aviso["botones"][0]["payload"])
    assert any(c["confirmada"] for d in s["agenda"] for c in d["citas"])

    s = escribir("Quiero hablar con una persona")
    assert s["en_manos_de_persona"] and s["derivaciones"][0]["nombre"] == "Valeria"
    assert not sim.devolver()["en_manos_de_persona"]
    assert len(sim.reiniciar()["mensajes"]) == 0
    assert agenda.citas_de(neg, OTRO)  # las de ejemplo vuelven a estar
