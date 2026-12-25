"""Webhook de WhatsApp (FastAPI).

Regla operativa de Meta: responder 200 rápido SIEMPRE. Si el webhook tarda o
devuelve 5xx repetidos, Meta pausa la suscripción. Por eso el POST valida, encola
el procesamiento en segundo plano y contesta al toque.

    uvicorn agente.servidor:app --port 8000
"""

import hmac
import json
import logging
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Request, Response

from . import (
    almacen, botones, config, consola, conversaciones, derivacion, negocio as mod_negocio,
    proveedor, whatsapp,
)
from .cerebro import responder
from .herramientas import Efectos

consola.preparar()  # los logs llevan el nombre del negocio, con tildes
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s | %(message)s"
)
log = logging.getLogger("agente.servidor")

NEG = mod_negocio.cargar()

RESPUESTA_NO_TEXTO = (
    "Por ahora solo puedo leer mensajes escritos 🙏 ¿Me cuenta por texto en qué "
    "puedo ayudarle?"
)


@asynccontextmanager
async def arranque(app: FastAPI):
    faltan = config.faltantes_para_whatsapp()
    if faltan:
        log.warning("Faltan variables de entorno: %s (ver .env.example)", ", ".join(faltan))
    log.info("Atendiendo el WhatsApp de: %s (%s) · IA=%s/%s · agenda=%s · Graph API %s",
             NEG.nombre, NEG.slug, config.LLM_PROVEEDOR, proveedor.perfil().modelo,
             config.AGENDA_BACKEND, config.GRAPH_API_VERSION)
    yield


app = FastAPI(title=f"Agente WhatsApp — {NEG.nombre}", lifespan=arranque)


@app.get("/salud")
def salud() -> dict[str, object]:
    return {
        "negocio": NEG.slug,
        "ia": f"{config.LLM_PROVEEDOR} · {proveedor.perfil().modelo}",
        "agenda": config.AGENDA_BACKEND,
        "graph_api": config.GRAPH_API_VERSION,
        "variables_faltantes": config.faltantes_para_whatsapp(),
    }


@app.get("/webhook")
def verificar(request: Request) -> Response:
    """Verificación de Meta: si el token coincide, devolver el challenge tal cual."""
    p = request.query_params
    esperado = config.WEBHOOK_VERIFY_TOKEN
    recibido = p.get("hub.verify_token", "")
    # Sin token configurado no se acepta nada: si no, un token vacío pasaría.
    if p.get("hub.mode") == "subscribe" and esperado and hmac.compare_digest(
        recibido.encode(), esperado.encode()
    ):
        log.info("Webhook verificado por Meta")
        return Response(content=p.get("hub.challenge", ""), media_type="text/plain")
    log.warning("Verificación rechazada (token no coincide)")
    return Response(content="token invalido", status_code=403)


@app.post("/webhook")
async def recibir(request: Request, tareas: BackgroundTasks) -> Response:
    crudo = await request.body()
    if not whatsapp.firma_valida(crudo, request.headers.get("X-Hub-Signature-256", "")):
        log.warning("Webhook rechazado: la firma no es de Meta")
        return Response(status_code=403)
    try:
        cuerpo = json.loads(crudo)
    except ValueError:
        return Response(status_code=200)  # 200 igual: que Meta no reintente basura

    for mensaje in whatsapp.extraer_mensajes(cuerpo):
        if mensaje["telefono"]:
            tareas.add_task(procesar, mensaje)
    return Response(status_code=200)


def procesar(mensaje: dict) -> None:
    """Todo el trabajo del turno, ya fuera del ciclo de respuesta a Meta."""
    chat = conversaciones.obtener(NEG.slug, mensaje["telefono"], mensaje.get("nombre_perfil", ""))
    with chat.candado:
        _procesar(chat, mensaje)


def _procesar(chat: conversaciones.Chat, mensaje: dict) -> None:
    if not chat.registrar_entrante(mensaje["id"]):
        log.info("Mensaje repetido %s, ignorado", mensaje["id"])
        return

    if mensaje["id"]:
        whatsapp.marcar_leido(mensaje["id"])

    # Botón del recordatorio: confirmar y cancelar se resuelven sin llamar al modelo, y se
    # atienden aunque el chat esté en handoff (son acciones sobre la cita, no charla).
    boton = botones.interpretar(mensaje.get("payload", ""))
    if boton:
        accion, id_cita = boton
        respuesta = botones.responder_mecanico(NEG, accion, id_cita, chat.telefono)
        if respuesta is not None:
            log.info("[%s] botón %s %s", chat.telefono, accion, id_cita)
            whatsapp.enviar_texto(chat.telefono, respuesta)
            return
        texto = botones.texto_para_modelo(accion, id_cita)
    else:
        texto = (mensaje.get("texto") or "").strip()

    if chat.esta_mudo():
        # Este chat está en manos del dueño: el bot no pisa la conversación.
        log.info("Chat %s en handoff, el bot no responde", chat.telefono)
        return

    if not texto:
        whatsapp.enviar_texto(chat.telefono, RESPUESTA_NO_TEXTO)
        return

    log.info("[%s] cliente: %s", chat.telefono, texto)
    respuesta, efectos = responder(NEG, chat, texto)
    conversaciones.guardar(chat)
    log.info("[%s] agente: %s", chat.telefono, respuesta.replace("\n", " ⏎ "))

    whatsapp.enviar_texto(chat.telefono, respuesta)
    aplicar_efectos(chat, efectos)


def aplicar_efectos(chat: conversaciones.Chat, efectos: Efectos) -> None:
    for cita in efectos.citas_creadas:
        log.info("Cita registrada: %s — %s", cita["cuando_texto"], cita["cliente"])
    for cita in efectos.citas_reprogramadas:
        log.info("Cita movida: %s — %s", cita["cuando_texto"], cita["cliente"])
    for cita in efectos.citas_canceladas:
        log.info("Cita cancelada: %s — %s", cita["cuando_texto"], cita["cliente"])

    if efectos.derivar:
        chat.silenciar()
        id_derivacion = almacen.registrar_derivacion(
            NEG.slug, chat.telefono, chat.nombre_perfil,
            efectos.motivo_handoff, efectos.resumen_handoff,
        )
        motivo = derivacion.MOTIVOS[efectos.motivo_handoff]
        if avisar_al_dueno(chat, f"{motivo}. {efectos.resumen_handoff}"):
            almacen.marcar_avisado(NEG.slug, id_derivacion)


def avisar_al_dueno(chat: conversaciones.Chat, resumen: str) -> bool:
    """Handoff: el dueño se entera de que un cliente lo necesita.

    Ojo con la ventana de 24 h: el dueño rara vez le escribió al número del negocio,
    así que en producción este aviso va como plantilla utility aprobada
    (`plantillas.aviso_handoff` en el JSON del negocio). Si no hay plantilla, se
    intenta texto libre — sirve en el demo y queda logueado si falla.
    """
    destino = "".join(c for c in (NEG.telefono_dueno_handoff or "") if c.isdigit())
    quien = chat.nombre_perfil or chat.telefono
    aviso = f"👋 {NEG.nombre_corto()}: {quien} (+{chat.telefono}) necesita atención. {resumen}"

    if _es_placeholder(NEG.telefono_dueno_handoff, destino):
        # En el demo el número del dueño todavía es de relleno: el aviso queda en el log.
        log.warning("HANDOFF (sin número real de dueño) — %s", aviso)
        return False

    plantilla = (NEG._crudo.get("plantillas") or {}).get("aviso_handoff")
    if plantilla:
        r = whatsapp.enviar_plantilla(
            destino, plantilla["nombre"], plantilla.get("idioma", "es_PE"),
            [f"{quien} (+{chat.telefono})", resumen],
        )
    else:
        r = whatsapp.enviar_texto(destino, aviso)

    if not r.get("ok"):
        log.error("No se pudo avisar al dueño (%s). Aviso: %s", r.get("error"), aviso)
    return bool(r.get("ok"))


def _es_placeholder(original: str, solo_digitos: str) -> bool:
    """"+51 9XX XXX XXX" o "+51 999 999 999" son rellenos de la plantilla del config."""
    if len(solo_digitos) < 9:
        return True
    if "x" in (original or "").lower():
        return True
    sin_pais = solo_digitos[2:] if solo_digitos.startswith("51") else solo_digitos
    return len(set(sin_pais)) == 1
