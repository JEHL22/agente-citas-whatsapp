"""El turno de conversación: el modelo con herramientas, hasta que tenga una respuesta.

Entra el texto del cliente, sale el texto que se le manda por WhatsApp más los
efectos del turno (citas creadas/canceladas/movidas, derivación a humano).

El historial se guarda en el formato estándar de la API estilo OpenAI (roles user /
assistant / tool), que es el que hablan todos los proveedores.
"""

import json
import logging

from . import derivacion, herramientas, proveedor
from .conversaciones import Chat
from .negocio import Negocio, system_prompt

log = logging.getLogger("agente.cerebro")

# Tope de vueltas del loop de herramientas. Agendar usa 2 (consultar y agendar);
# reprogramar usa 3 (mis_citas, consultar, reprogramar). Más que esto es que algo se trabó.
MAX_VUELTAS = 6

# Respuestas de WhatsApp: cortas. Además evita que el modelo se explaye.
MAX_TOKENS = 500

MENSAJE_DE_FALLA = (
    "Disculpe, tuve un problema para responderle. En un momento le escribe una "
    "persona del negocio."
)


def responder(neg: Negocio, chat: Chat, texto_cliente: str) -> tuple[str, herramientas.Efectos]:
    efectos = herramientas.Efectos()
    chat.historial.append({"role": "user", "content": texto_cliente})
    chat.recortar()

    regla = derivacion.por_regla(neg, texto_cliente)
    if regla:
        chat.historial.append({"role": "assistant", "content": regla.respuesta})
        _derivar(efectos, regla.motivo, f'Escribió: "{texto_cliente[:200]}"')
        return regla.respuesta, efectos

    herramientas_def = herramientas.definiciones(neg)
    prompt = system_prompt(neg)

    for _ in range(MAX_VUELTAS):
        try:
            mensaje = proveedor.responder(prompt, chat.historial, herramientas_def, MAX_TOKENS)
        except Exception:
            log.exception("Falló la llamada al modelo")
            _derivar(efectos, "falla_tecnica", "El agente no pudo responder (error técnico).")
            return MENSAJE_DE_FALLA, efectos

        chat.historial.append(proveedor.a_dict(mensaje))
        llamadas = getattr(mensaje, "tool_calls", None)

        if not llamadas:
            texto = (mensaje.content or "").strip()
            if not texto:
                # Sin texto y sin herramientas no hay nada que mandarle al cliente.
                _derivar(efectos, "falla_tecnica", "El agente se quedó sin respuesta.")
                return MENSAJE_DE_FALLA, efectos
            return texto, efectos

        for llamada in llamadas:
            nombre = llamada.function.name
            try:
                args = json.loads(llamada.function.arguments or "{}")
            except json.JSONDecodeError:
                # Un modelo barato a veces manda argumentos rotos: se le dice y sigue.
                args = {}
                log.warning("Argumentos ilegibles en %s: %s", nombre, llamada.function.arguments)
            log.info("herramienta %s %s", nombre, args)
            salida = herramientas.ejecutar(neg, nombre, args, chat.telefono, efectos)
            chat.historial.append(
                {
                    "role": "tool",
                    "tool_call_id": llamada.id,
                    "name": nombre,
                    "content": json.dumps(salida, ensure_ascii=False),
                }
            )

    log.warning("Se agotaron las vueltas de herramientas para %s", chat.telefono)
    _derivar(efectos, "falla_tecnica", "La conversación se trabó agendando.")
    return MENSAJE_DE_FALLA, efectos


def _derivar(efectos: herramientas.Efectos, motivo: str, resumen: str) -> None:
    efectos.derivar = True
    efectos.motivo_handoff = motivo
    efectos.resumen_handoff = resumen
