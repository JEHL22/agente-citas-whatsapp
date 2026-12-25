"""Simulador de consola: conversar con el agente sin Meta ni túnel.

No manda nada por WhatsApp. Con un proveedor de IA real gasta sus tokens; con --demo
responden reglas fijas, sin clave ni costo.

    python probar.py                    # chat interactivo
    python probar.py --demo             # lo mismo, sin IA ni clave
    python probar.py --guion            # conversación corta: precio y cita
    python probar.py --guion-completo   # agendar + reprogramar + cancelar + handoff
    python probar.py --negocio otro     # otro negocio

En el chat interactivo, `/boton CONFIRMAR:c0001` simula que el cliente tocó un botón
del recordatorio (también REPROGRAMAR:… y CANCELAR:…).
"""

import argparse
import sys

from agente import botones, config, consola, conversaciones, derivacion, negocio as mod_negocio
from agente.cerebro import responder

consola.preparar()

GUION_CORTO = [
    "Hola, ¿cuánto cuesta la terapia física?",
    "¿Tienen espacio el martes en la tarde?",
    "El primero está bien",
    "Valeria",
]

GUION_COMPLETO = GUION_CORTO + [
    "Disculpe, ¿puedo cambiar mi cita para el jueves en la tarde?",
    "El segundo está bien",
    "Mejor cancélela, me salió un viaje",
    "Sí, cancélela por favor",
    "Gracias, quisiera hablar con el fisioterapeuta sobre un dolor que tengo",
]

VERDE, GRIS, AZUL, RESET = "\033[92m", "\033[90m", "\033[94m", "\033[0m"

TELEFONO_PRUEBA = "51900000001"


def mostrar_efectos(neg, efectos) -> None:
    for cita in efectos.citas_creadas:
        print(f"{GRIS}  [agenda] cita {cita['id']}: {cita['cuando_texto']} — "
              f"{cita['servicio']} — {cita['cliente']} ({cita['profesional']}){RESET}")
    for cita in efectos.citas_reprogramadas:
        print(f"{GRIS}  [agenda] cita {cita['id']} movida a {cita['cuando_texto']}{RESET}")
    for cita in efectos.citas_canceladas:
        print(f"{GRIS}  [agenda] cita {cita['id']} cancelada{RESET}")
    if efectos.derivar:
        print(f"{GRIS}  [handoff] se avisaría al dueño: {derivacion.MOTIVOS[efectos.motivo_handoff]}. "
              f"{efectos.resumen_handoff}{RESET}")
        print(f"{GRIS}  [handoff] el bot deja de responder este chat{RESET}")
    if efectos.citas_creadas or efectos.citas_reprogramadas or efectos.citas_canceladas or efectos.derivar:
        print()


def turno(neg, chat, texto: str) -> None:
    print(f"{AZUL}Cliente:{RESET} {texto}")
    respuesta, efectos = responder(neg, chat, texto)
    conversaciones.guardar(chat)
    print(f"{VERDE}{neg.nombre_corto()}:{RESET} {respuesta}\n")
    mostrar_efectos(neg, efectos)
    if efectos.derivar:
        chat.silenciar()


def boton(neg, chat, payload: str) -> None:
    accion_id = botones.interpretar(payload)
    if not accion_id:
        print(f"{GRIS}  payload inválido; ejemplo: /boton CONFIRMAR:c0001{RESET}\n")
        return
    accion, id_cita = accion_id
    print(f"{AZUL}Cliente:{RESET} [toca el botón {accion} de la cita {id_cita}]")
    respuesta = botones.responder_mecanico(neg, accion, id_cita, chat.telefono)
    if respuesta is not None:
        print(f"{VERDE}{neg.nombre_corto()}:{RESET} {respuesta}\n")
        return
    respuesta, efectos = responder(neg, chat, botones.texto_para_modelo(accion, id_cita))
    conversaciones.guardar(chat)
    print(f"{VERDE}{neg.nombre_corto()}:{RESET} {respuesta}\n")
    mostrar_efectos(neg, efectos)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--negocio", default=None, help="slug de negocios/<slug>.json")
    ap.add_argument("--guion", action="store_true", help="precio y cita")
    ap.add_argument("--guion-completo", action="store_true", help="agendar, mover, cancelar, handoff")
    ap.add_argument("--demo", action="store_true", help="reglas fijas en vez de IA, sin clave")
    args = ap.parse_args()
    if args.demo:
        config.LLM_PROVEEDOR = "demo"
    if args.negocio:
        config.NEGOCIO_SLUG = args.negocio

    neg = mod_negocio.cargar(args.negocio)
    chat = conversaciones.obtener(neg.slug, TELEFONO_PRUEBA, "Valeria")
    chat.reactivar()  # por si una corrida anterior lo dejó en handoff
    chat.historial.clear()  # cada corrida del simulador es una conversación nueva

    print(f"\n{GRIS}— Simulador · {neg.nombre} · {neg.ahora():%d/%m %H:%M} · "
          f"chat {TELEFONO_PRUEBA} —{RESET}\n")

    guion = GUION_COMPLETO if args.guion_completo else (GUION_CORTO if args.guion else None)
    if guion:
        for mensaje in guion:
            if chat.esta_mudo():
                print(f"{GRIS}(chat en handoff: el bot ya no responde){RESET}")
                break
            turno(neg, chat, mensaje)
        return 0

    print(f"{GRIS}(escribe y enter; /boton ACCION:id simula un botón; Ctrl+C para salir){RESET}\n")
    while True:
        try:
            texto = input(f"{AZUL}Tú:{RESET} ").strip()
        except (KeyboardInterrupt, EOFError):
            print()
            return 0
        if not texto:
            continue
        if texto.startswith("/boton"):
            boton(neg, chat, texto.split(maxsplit=1)[1] if " " in texto else "")
            continue
        if chat.esta_mudo():
            print(f"{GRIS}(chat en handoff; escribe /reactivar para seguir probando){RESET}\n")
            if texto == "/reactivar":
                chat.reactivar()
            continue
        turno(neg, chat, texto)


if __name__ == "__main__":
    sys.exit(main())
