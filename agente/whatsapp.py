"""Cliente de la WhatsApp Cloud API oficial de Meta.

Solo API oficial: las librerías que imitan WhatsApp Web hacen que Meta bloquee el
número del negocio. Dos formas de escribir:
- texto libre: SOLO dentro de la ventana de 24 h (respondiendo a un mensaje entrante);
- plantilla aprobada: única forma de iniciar conversación o escribir fuera de ventana.
"""

import hashlib
import hmac
import logging
from typing import Any

import httpx

from . import config

log = logging.getLogger("agente.whatsapp")

TIMEOUT = httpx.Timeout(15.0)


def _url() -> str:
    return (
        f"https://graph.facebook.com/{config.GRAPH_API_VERSION}"
        f"/{config.WHATSAPP_PHONE_NUMBER_ID}/messages"
    )


def _cabeceras() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }


def _enviar(carga: dict[str, Any]) -> dict[str, Any]:
    try:
        r = httpx.post(_url(), headers=_cabeceras(), json=carga, timeout=TIMEOUT)
    except httpx.HTTPError as e:
        log.error("No se pudo llegar a la API de WhatsApp: %s", e)
        return {"ok": False, "error": str(e)}

    if r.status_code >= 400:
        # Los típicos: 401 token vencido (el temporal dura 24 h), 131030 destinatario
        # no registrado en el test number, 131047 fuera de la ventana de 24 h.
        log.error("WhatsApp respondió %s: %s", r.status_code, r.text)
        return {"ok": False, "status": r.status_code, "error": r.text}

    return {"ok": True, "respuesta": r.json()}


def enviar_texto(telefono: str, texto: str) -> dict[str, Any]:
    """Texto libre. Solo válido dentro de la ventana de 24 h."""
    return _enviar(
        {
            "messaging_product": "whatsapp",
            "to": telefono,
            "type": "text",
            "text": {"body": texto[:4000], "preview_url": False},
        }
    )


def enviar_plantilla(
    telefono: str,
    nombre: str,
    idioma: str = "es_PE",
    parametros: list[str] | None = None,
    botones_payload: list[str] | None = None,
) -> dict[str, Any]:
    """Plantilla aprobada por Meta. Los recordatorios de cita van como categoría utility.

    `botones_payload`: un payload por botón de respuesta rápida, en el orden en que
    los botones están en la plantilla. Ese payload vuelve en el webhook cuando el
    cliente lo toca (así se sabe a qué cita responde).
    """
    plantilla: dict[str, Any] = {"name": nombre, "language": {"code": idioma}}
    componentes: list[dict[str, Any]] = []
    if parametros:
        componentes.append(
            {"type": "body", "parameters": [{"type": "text", "text": p} for p in parametros]}
        )
    for i, payload in enumerate(botones_payload or []):
        componentes.append(
            {
                "type": "button",
                "sub_type": "quick_reply",
                "index": str(i),
                "parameters": [{"type": "payload", "payload": payload}],
            }
        )
    if componentes:
        plantilla["components"] = componentes
    return _enviar(
        {"messaging_product": "whatsapp", "to": telefono, "type": "template", "template": plantilla}
    )


def marcar_leido(id_mensaje: str) -> dict[str, Any]:
    """El doble check azul: al cliente le confirma que su mensaje llegó."""
    return _enviar(
        {"messaging_product": "whatsapp", "status": "read", "message_id": id_mensaje}
    )


def firmar(cuerpo: bytes, secreto: str) -> str:
    return "sha256=" + hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()


def firma_valida(cuerpo: bytes, firma: str) -> bool:
    """¿Este POST lo mandó Meta? (cabecera X-Hub-Signature-256).

    Sin esto, quien descubra la URL podría hacerse pasar por cualquier teléfono y
    cancelar citas ajenas. Si falta el secreto se rechaza todo: mejor un webhook que
    no anda y lo dice en el log, que uno abierto.
    """
    if not config.WHATSAPP_APP_SECRET:
        log.error("Falta WHATSAPP_APP_SECRET: no se puede comprobar quién manda el mensaje")
        return False
    esperada = firmar(cuerpo, config.WHATSAPP_APP_SECRET)
    return hmac.compare_digest(esperada.encode(), (firma or "").encode())


def extraer_mensajes(cuerpo: Any) -> list[dict[str, Any]]:
    """Saca los mensajes de clientes del JSON anidado del webhook.

    Meta puede juntar varios en una sola entrega. Lista vacía si no hay ninguno (p. ej.
    `statuses`, que son acuses de entrega/lectura y aquí no se usan).
    """
    salida: list[dict[str, Any]] = []
    try:
        for entrada in cuerpo["entry"]:
            for cambio in entrada["changes"]:
                valor = cambio["value"]
                salida += [_mensaje(m, valor) for m in valor.get("messages") or []]
    except (KeyError, IndexError, TypeError, AttributeError):
        log.warning("Webhook con una forma inesperada, se ignora lo que no se entiende")
    return salida


def _mensaje(m: dict[str, Any], valor: dict[str, Any]) -> dict[str, Any]:
    contactos = valor.get("contacts") or [{}]
    contacto = next((c for c in contactos if c.get("wa_id") == m.get("from")), contactos[0])
    nombre = (contacto.get("profile") or {}).get("name", "")
    texto, payload = _texto_y_payload(m)

    return {
        "id": m.get("id", ""),
        "telefono": m.get("from", ""),
        "nombre_perfil": nombre,
        "tipo": m.get("type", ""),
        "texto": texto,
        "payload": payload,
        "timestamp": m.get("timestamp", ""),
    }


def _texto_y_payload(m: dict[str, Any]) -> tuple[str, str]:
    """El MVP entiende texto; de los botones se toma el texto y el payload que mandamos."""
    tipo = m.get("type")
    if tipo == "text":
        return (m.get("text") or {}).get("body", ""), ""
    if tipo == "button":
        b = m.get("button") or {}
        return b.get("text", ""), b.get("payload", "")
    if tipo == "interactive":
        inter = m.get("interactive") or {}
        for clave in ("button_reply", "list_reply"):
            if clave in inter:
                return inter[clave].get("title", ""), inter[clave].get("id", "")
    return "", ""
