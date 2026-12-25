"""Qué hacer cuando el cliente toca un botón del recordatorio.

El recordatorio de 24 h sale con tres botones de respuesta rápida; cada uno vuelve por
el webhook con un payload `ACCION:id_cita`. Confirmar y cancelar son mecánicos y se
resuelven sin llamar al modelo (gratis y al instante); reprogramar necesita conversación.
"""

import re

from . import agenda
from .negocio import Negocio

PATRON = re.compile(r"^(CONFIRMAR|CANCELAR|REPROGRAMAR):(c\d{4})$")


def payloads_para(id_cita: str) -> list[str]:
    """En el orden de los botones de la plantilla: Confirmar, Reprogramar, Cancelar."""
    return [f"CONFIRMAR:{id_cita}", f"REPROGRAMAR:{id_cita}", f"CANCELAR:{id_cita}"]


def interpretar(payload: str) -> tuple[str, str] | None:
    m = PATRON.match((payload or "").strip())
    return (m.group(1), m.group(2)) if m else None


def responder_mecanico(neg: Negocio, accion: str, id_cita: str, telefono: str) -> str | None:
    """Texto de respuesta para CONFIRMAR / CANCELAR. None si la acción necesita al modelo."""
    if accion == "CONFIRMAR":
        r = agenda.confirmar_por_cliente(neg, id_cita, telefono)
        if r["ok"]:
            c = r["cita"]
            return f"¡Gracias, {c['cliente']}! Su cita del {c['cuando_texto']} queda confirmada. Lo esperamos 🙌"
        return "No encontramos una cita pendiente con ese número. ¿Me cuenta qué necesita?"

    if accion == "CANCELAR":
        r = agenda.cancelar(neg, id_cita, telefono, por="cliente_boton")
        if r["ok"]:
            c = r["cita"]
            return (
                f"Listo, su cita del {c['cuando_texto']} quedó cancelada. "
                f"Cuando quiera agendar otra, escríbanos por aquí 🙂"
            )
        return "Esa cita ya no estaba pendiente. Si necesita algo más, escríbanos por aquí."

    return None


def texto_para_modelo(accion: str, id_cita: str) -> str:
    """Lo que ve el modelo cuando el botón necesita conversación (reprogramar)."""
    return (
        f"[El cliente tocó el botón Reprogramar en el recordatorio de su cita {id_cita}. "
        f"Ayúdale a elegir otro día y hora: usa mis_citas y consultar_disponibilidad, y "
        f"al final reprogramar_cita. No menciones el id.]"
    )
