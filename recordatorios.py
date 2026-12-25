"""Recordatorios anti no-show: los mensajes que el negocio inicia antes de la cita.

Dos toques:
- 24 h antes: recordatorio con botones Confirmar / Reprogramar / Cancelar.
- 2 h antes: recordatorio corto con la hora y la dirección.

Un mensaje iniciado por el negocio NO puede ser texto libre: va como plantilla
aprobada por Meta, categoría **utility**. Las plantillas se declaran en
negocios/<slug>.json bajo "plantillas" (recordatorio_24h, recordatorio_2h) con el
texto exacto a aprobar en el Business Manager.

Pensado para correr cada 10-15 minutos (Programador de tareas de Windows o cron):

    python recordatorios.py            # muestra a quién le tocaría (no envía nada)
    python recordatorios.py --enviar   # manda de verdad
"""

import argparse
import sys
from datetime import date, timedelta

from agente import agenda, almacen, botones, consola, negocio as mod_negocio, whatsapp

consola.preparar()

# El de 24 h se manda entre 24 h y 3 h antes (si la cita se agendó tarde, no llega
# a tiempo y lo cubre el de 2 h). El de 2 h, entre 2 h y 15 min antes.
VENTANA_24H = (timedelta(hours=3), timedelta(hours=24))
VENTANA_2H = (timedelta(minutes=15), timedelta(hours=2))


def _cuando(cita: dict) -> str:
    return agenda.formato_amigable(date.fromisoformat(cita["fecha"]), cita["hora"])


def pendientes(neg) -> list[tuple[str, dict]]:
    """[(tipo, cita)] de lo que toca enviar ahora mismo."""
    ahora = neg.ahora()
    hoy = ahora.date().isoformat()
    hasta = (ahora + timedelta(days=2)).date().isoformat()
    tareas: list[tuple[str, dict]] = []
    for cita in almacen.citas_entre(neg.slug, hoy, hasta):
        faltan = agenda.inicio_de(neg, cita) - ahora
        if not cita["rec_24h_enviado"] and VENTANA_24H[0] < faltan <= VENTANA_24H[1]:
            tareas.append(("24h", cita))
        if not cita["rec_2h_enviado"] and VENTANA_2H[0] < faltan <= VENTANA_2H[1]:
            tareas.append(("2h", cita))
    return tareas


def enviar(neg, tipo: str, cita: dict, plantillas: dict) -> dict:
    cuando = _cuando(cita)
    if tipo == "24h":
        p = plantillas["recordatorio_24h"]
        botones_payload = botones.payloads_para(cita["id"]) if p.get("botones_para_aprobar_en_meta") else None
        return whatsapp.enviar_plantilla(
            cita["telefono"], p["nombre"], p.get("idioma", "es_PE"),
            [cita["cliente"], cuando], botones_payload,
        )
    p = plantillas["recordatorio_2h"]
    hora = cuando.split(" a las ")[1]
    return whatsapp.enviar_plantilla(
        cita["telefono"], p["nombre"], p.get("idioma", "es_PE"),
        [cita["cliente"], hora, neg.direccion],
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--negocio", default=None)
    ap.add_argument("--enviar", action="store_true", help="sin esto solo lista, no envía")
    args = ap.parse_args()

    neg = mod_negocio.cargar(args.negocio)
    plantillas = neg._crudo.get("plantillas") or {}
    tareas = pendientes(neg)

    if not tareas:
        print("Nada que recordar ahora mismo.")
        return 0

    faltan = [t for t in ("recordatorio_24h", "recordatorio_2h") if t not in plantillas]
    if faltan:
        print(
            f"{neg.slug} no tiene en su config: {', '.join(faltan)}.\n"
            "Sin plantilla aprobada no se puede escribir primero: Meta rechaza el "
            "texto libre fuera de la ventana de 24 h (error 131047)."
        )
        return 1

    for tipo, cita in tareas:
        print(f"[{tipo:>3}] {cita['id']} · {cita['cliente']} (+{cita['telefono']}) · {_cuando(cita)}")
        if not args.enviar:
            continue
        r = enviar(neg, tipo, cita, plantillas)
        if r.get("ok"):
            campo = "rec_24h_enviado" if tipo == "24h" else "rec_2h_enviado"
            almacen.actualizar_cita(neg.slug, cita["id"], **{campo: 1})
            print("      enviado ✓")
        else:
            print(f"      FALLÓ: {r.get('error')}")

    if not args.enviar:
        print("\n(nada enviado — agrega --enviar cuando quieras mandarlos de verdad)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
