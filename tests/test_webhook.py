import asyncio
import json

import httpx
import pytest
from conftest import FISICA, MIERCOLES, TEL

from agente import agenda, almacen, botones, config, conversaciones, servidor, whatsapp


def pedir(metodo, ruta, **kw):
    async def _pedir():
        transporte = httpx.ASGITransport(app=servidor.app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://prueba") as c:
            return await c.request(metodo, ruta, **kw)

    return asyncio.run(_pedir())


def de_meta(*mensajes):
    valor = {"contacts": [{"profile": {"name": "Valeria"}, "wa_id": TEL}], "messages": list(mensajes)}
    return {"entry": [{"changes": [{"value": valor}]}]}


def texto(cuerpo, i="1"):
    return {"from": TEL, "id": f"wamid.{i}", "type": "text", "text": {"body": cuerpo}}


def entregar(cuerpo, secreto="secreto-de-prueba"):
    crudo = json.dumps(cuerpo).encode()
    return pedir("POST", "/webhook", content=crudo,
                 headers={"X-Hub-Signature-256": whatsapp.firmar(crudo, secreto)})


def test_verificacion_de_meta():
    p = {"hub.mode": "subscribe", "hub.verify_token": "verificacion-de-prueba", "hub.challenge": "4321"}
    assert pedir("GET", "/webhook", params=p).text == "4321"
    assert pedir("GET", "/webhook", params=p | {"hub.verify_token": "otro"}).status_code == 403


def test_sin_token_configurado_no_se_verifica_a_nadie(monkeypatch):
    monkeypatch.setattr(config, "WEBHOOK_VERIFY_TOKEN", "")
    p = {"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}
    assert pedir("GET", "/webhook", params=p).status_code == 403


def test_rechaza_mensajes_que_no_firmo_meta(neg, enviados, monkeypatch):
    cuerpo = de_meta(texto("quiero hablar con una persona"))
    assert entregar(cuerpo, "otro-secreto").status_code == 403
    assert pedir("POST", "/webhook", json=cuerpo).status_code == 403
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    assert entregar(cuerpo, "").status_code == 403
    assert enviados == [] and almacen.derivaciones_abiertas(neg.slug) == []


def test_mensaje_firmado_recibe_respuesta(enviados, modelo_demo):
    assert entregar(de_meta(texto("¿Cuánto cuesta la terapia física?"))).status_code == 200
    respuestas = [c for c in enviados if c.get("type") == "text"]
    assert len(respuestas) == 1 and respuestas[0]["to"] == TEL and "S/ 65" in respuestas[0]["text"]["body"]


def test_un_reintento_de_meta_no_se_contesta_dos_veces(enviados, modelo_demo):
    for _ in range(2):
        entregar(de_meta(texto("hola")))
    assert len([c for c in enviados if c.get("type") == "text"]) == 1


def test_varios_mensajes_en_una_entrega(enviados, modelo_demo):
    entregar(de_meta(texto("hola", "1"), texto("¿dónde quedan?", "2")))
    assert len([c for c in enviados if c.get("type") == "text"]) == 2


def test_audio_o_foto_pide_que_escriba(enviados):
    entregar(de_meta({"from": TEL, "id": "wamid.a", "type": "audio", "audio": {}}))
    assert enviados[-1]["text"]["body"] == servidor.RESPUESTA_NO_TEXTO


@pytest.mark.parametrize("cuerpo", [
    {"entry": [{"changes": [{"value": {"statuses": [{"status": "delivered"}]}}]}]}, {"foo": 1}, [], None,
])
def test_ignora_lo_que_no_es_un_mensaje(cuerpo, enviados):
    assert entregar(cuerpo).status_code == 200 and enviados == []


def test_la_plantilla_lleva_tres_botones_con_su_accion(enviados):
    whatsapp.enviar_plantilla(TEL, "recordatorio_cita_24h", "es_PE", ["Valeria", "mañana"], botones.payloads_para("c0001"))
    cuerpo, *tres = enviados[0]["template"]["components"]
    assert cuerpo["type"] == "body"
    assert [b["parameters"][0]["payload"] for b in tres] == ["CONFIRMAR:c0001", "REPROGRAMAR:c0001", "CANCELAR:c0001"]


@pytest.mark.parametrize("payload", ["hola", "BORRAR:c0001", "CONFIRMAR:c1", ""])
def test_payload_de_boton_invalido(payload):
    assert botones.interpretar(payload) is None


def boton(accion, id_cita, i):
    return {"from": TEL, "id": f"wamid.b{i}", "type": "button",
            "button": {"text": accion.title(), "payload": f"{accion}:{id_cita}"}}


def test_confirmar_y_cancelar_por_boton_no_usan_el_modelo(neg, enviados):
    """Y funcionan aunque el chat esté en manos de una persona."""
    cita = agenda.agendar(neg, MIERCOLES, "09:00", FISICA, "Valeria", TEL)["cita"]
    conversaciones.obtener(neg.slug, TEL).silenciar()
    entregar(de_meta(boton("CONFIRMAR", cita["id"], 1)))
    assert almacen.obtener_cita(neg.slug, cita["id"])["confirmada_por_cliente"] == 1
    entregar(de_meta(boton("CANCELAR", cita["id"], 2)))
    assert almacen.obtener_cita(neg.slug, cita["id"])["estado"] == "cancelada"
    assert "cancelada" in enviados[-1]["text"]["body"]


def test_reprogramar_por_boton_abre_conversacion(neg, enviados, modelo_demo):
    cita = agenda.agendar(neg, MIERCOLES, "09:00", FISICA, "Valeria", TEL)["cita"]
    entregar(de_meta(boton("REPROGRAMAR", cita["id"], 1)))
    assert "¿Para qué día la cambiamos?" in enviados[-1]["text"]["body"]
