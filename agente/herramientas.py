"""Las herramientas que el modelo puede usar (tool calling) y su ejecución.

Seis, y no más: consultar disponibilidad, agendar, ver mis citas, cancelar,
reprogramar y derivar a humano. Precios, horarios y dirección ya están en el system
prompt y no necesitan una llamada.

Las definiciones van en el formato estándar de la API estilo OpenAI, que es el que
entienden Gemini, OpenAI, DeepSeek, Groq y OpenRouter por igual.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from . import agenda, derivacion
from .negocio import DIAS_BONITOS, DIAS_ES, Negocio

# Cuántos días hacia adelante busca alternativas cuando el día pedido está lleno o cerrado.
DIAS_A_EXPLORAR = 7

# Cuántos horarios ve el modelo. Tiene que ver el día COMPLETO: si solo ve los
# primeros, cree que el negocio cierra temprano y le dice al cliente que no hay tarde
# (pasó en una prueba). El prompt le pide ofrecer solo 2 o 3 de la lista.
MAX_HORARIOS_MOSTRADOS = 30
MAX_HORARIOS_EN_ALTERNATIVAS = 6


def definiciones(neg: Negocio) -> list[dict[str, Any]]:
    servicios = " | ".join(s["nombre"] for s in neg.servicios)
    prop_servicio = {
        "type": "string",
        "description": f"Nombre del servicio tal como figura en la lista del negocio: {servicios}",
    }
    prop_fecha = {
        "type": "string",
        "description": (
            "Fecha en formato AAAA-MM-DD. Calcúlala a partir de la fecha de hoy que "
            "aparece en tus instrucciones (ej. 'mañana', 'el sábado')."
        ),
    }
    prop_hora = {"type": "string", "description": "HH:MM en 24 horas, ej. 15:30"}

    con_profesional: dict[str, Any] = {}
    if neg.cliente_elige_profesional():
        elegibles = [p for p in neg.lista_profesionales() if p.elegible_por_cliente]
        con_profesional = {
            "profesional_id": {
                "type": "string",
                "enum": [p.id for p in elegibles],
                "description": (
                    "Solo si el cliente pidió a alguien en particular. Si dijo 'el "
                    "primero disponible' o no le importa, omítelo. Ids: "
                    + ", ".join(f"{p.id} = {p.nombre}" for p in elegibles)
                ),
            }
        }

    definiciones_crudas = [
        {
            "name": "consultar_disponibilidad",
            "description": (
                "Devuelve los horarios libres de un día concreto para un servicio. Úsala "
                "SIEMPRE antes de hablar de espacios, huecos u horas disponibles; nunca "
                "afirmes disponibilidad sin haberla consultado. Si el día está lleno o "
                "cerrado, también devuelve alternativas de los días siguientes."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"fecha": prop_fecha, "servicio": prop_servicio, **con_profesional},
                "required": ["fecha"],
            },
        },
        {
            "name": "agendar_cita",
            "description": (
                "Registra una cita NUEVA en la agenda del negocio. Llámala solo cuando ya "
                "tengas servicio, fecha, hora y nombre del cliente, y la hora haya salido "
                "de consultar_disponibilidad. Solo confirma la cita al cliente si esta "
                "herramienta responde ok. Para CAMBIAR una cita existente usa "
                "reprogramar_cita, no esta."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "fecha": prop_fecha,
                    "hora": prop_hora,
                    "nombre_cliente": {
                        "type": "string",
                        "description": "Nombre con el que se presentó el cliente.",
                    },
                    "servicio": prop_servicio,
                    **con_profesional,
                },
                "required": ["fecha", "hora", "nombre_cliente", "servicio"],
            },
        },
        {
            "name": "mis_citas",
            "description": (
                "Lista las citas pendientes de este cliente (por su número de WhatsApp). "
                "Llámala PRIMERO cuando quiera cancelar, cambiar o preguntar por su cita: "
                "de aquí sale el id_cita que necesitan cancelar_cita y reprogramar_cita."
            ),
            "input_schema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "cancelar_cita",
            "description": (
                "Cancela una cita del cliente y libera el horario. Antes confirma con el "
                "cliente que de verdad quiere cancelar (no reprogramar). El id sale de mis_citas."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"id_cita": {"type": "string", "description": "Ej. c0012"}},
                "required": ["id_cita"],
            },
        },
        {
            "name": "reprogramar_cita",
            "description": (
                "Mueve una cita existente a otro día/hora manteniendo el mismo servicio. "
                "Pasos obligatorios: 1) mis_citas para tener el id de la cita original, "
                "2) consultar_disponibilidad para el nuevo horario, 3) esta herramienta. "
                "Nunca agendes una cita nueva para 'cambiar' una: quedarían las dos."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "id_cita": {"type": "string", "description": "Ej. c0012"},
                    "nueva_fecha": prop_fecha,
                    "nueva_hora": prop_hora,
                    **con_profesional,
                },
                "required": ["id_cita", "nueva_fecha", "nueva_hora"],
            },
        },
        {
            "name": "derivar_a_humano",
            "description": (
                "Avisa al encargado del negocio y deja de responder este chat. Úsala "
                "cuando: el cliente pide hablar con una persona, hay un reclamo o "
                "molestia, preguntan algo que no está en tus datos (precio o servicio no "
                "listado, temas clínicos, convenios, facturación), o algo se traba. "
                "Es mejor derivar que inventar."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "motivo": {
                        "type": "string",
                        "enum": ["pide_persona", "reclamo", "tema_medico", "fuera_de_guion", "otro"],
                    },
                    "resumen": {
                        "type": "string",
                        "description": "Una línea para el dueño: qué necesita este cliente.",
                    },
                },
                "required": ["motivo", "resumen"],
            },
        },
    ]

    return [
        {
            "type": "function",
            "function": {
                "name": d["name"],
                "description": d["description"],
                "parameters": d["input_schema"],
            },
        }
        for d in definiciones_crudas
    ]


@dataclass
class Efectos:
    """Lo que pasó durante el turno y el servidor tiene que atender después."""

    derivar: bool = False
    motivo_handoff: str = "otro"  # uno de derivacion.MOTIVOS
    resumen_handoff: str = ""
    citas_creadas: list[dict[str, Any]] = field(default_factory=list)
    citas_canceladas: list[dict[str, Any]] = field(default_factory=list)
    citas_reprogramadas: list[dict[str, Any]] = field(default_factory=list)


def _fecha(args: dict[str, Any], clave: str = "fecha") -> date | dict[str, Any]:
    try:
        return date.fromisoformat(str(args.get(clave, "")).strip())
    except ValueError:
        return {"error": "fecha_invalida", "formato_esperado": "AAAA-MM-DD"}


def _muestra_pareja(horas: list[str], maximo: int) -> list[str]:
    """Recorta conservando la primera y la última: el modelo debe ver todo el día."""
    if len(horas) <= maximo:
        return horas
    paso = (len(horas) - 1) / (maximo - 1)
    return sorted({horas[round(i * paso)] for i in range(maximo)})


def _resumen_dia(neg: Negocio, f: date, servicio: str | None, profesional_id: str | None) -> dict[str, Any]:
    huecos = agenda.huecos_libres(neg, f, servicio, profesional_id)
    horas = agenda.resumen_huecos(huecos)
    resumen: dict[str, Any] = {
        "fecha": f.isoformat(),
        "dia": DIAS_BONITOS[DIAS_ES[f.weekday()]],
        "horarios_libres": _muestra_pareja(horas, MAX_HORARIOS_MOSTRADOS),
    }
    if neg.cliente_elige_profesional() and not profesional_id and horas:
        por_hora: dict[str, list[str]] = {}
        for h in huecos:
            if h.hora in resumen["horarios_libres"]:
                prof = neg.profesional(h.profesional_id)
                por_hora.setdefault(h.hora, []).append(prof.nombre if prof else h.profesional_id)
        resumen["quien_atiende_por_hora"] = por_hora
    return resumen


def _cita_para_modelo(cita: dict[str, Any], neg: Negocio) -> dict[str, Any]:
    salida = {
        "id_cita": cita["id"],
        "cuando": cita["cuando_texto"],
        "servicio": cita["servicio"],
        "cliente": cita["cliente"],
    }
    if neg.cliente_elige_profesional():
        salida["con"] = cita.get("profesional")
    return salida


def ejecutar(
    neg: Negocio, nombre: str, args: dict[str, Any], telefono: str, efectos: Efectos
) -> dict[str, Any]:
    """Ejecuta una herramienta. Siempre devuelve un dict serializable para el modelo."""
    hoy = neg.ahora().date()

    if nombre == "consultar_disponibilidad":
        f = _fecha(args)
        if isinstance(f, dict):
            return f
        if f < hoy:
            return {"error": "fecha_pasada",
                    "nota": f"Hoy es {hoy.isoformat()}. Pide al cliente una fecha futura."}
        servicio = args.get("servicio") or None
        if servicio and neg.servicio(servicio) is None:
            return {"error": "servicio_desconocido",
                    "servicios": [s["nombre"] for s in neg.servicios]}
        profesional_id = args.get("profesional_id") or None

        pedido = _resumen_dia(neg, f, servicio, profesional_id)
        prof_ref = neg.lista_profesionales()[0]
        pedido["el_negocio_atiende_ese_dia"] = neg.horario_de(prof_ref, f) is not None
        bloqueo = neg.esta_bloqueado(prof_ref, f)
        if bloqueo:
            pedido["motivo_cerrado"] = bloqueo

        # Si ese día no sirve, el bot no debería tener que preguntar de nuevo:
        # se le dan alternativas cercanas en la misma respuesta.
        if not pedido["horarios_libres"]:
            alternativas = []
            for delta in range(1, DIAS_A_EXPLORAR + 1):
                otro = _resumen_dia(neg, f + timedelta(days=delta), servicio, profesional_id)
                if otro["horarios_libres"]:
                    otro["horarios_libres"] = _muestra_pareja(
                        otro["horarios_libres"], MAX_HORARIOS_EN_ALTERNATIVAS
                    )
                    otro.pop("quien_atiende_por_hora", None)
                    alternativas.append(otro)
                if len(alternativas) == 2:
                    break
            pedido["dias_alternativos"] = alternativas
        else:
            pedido["nota"] = (
                "Esta es la lista COMPLETA de horarios libres de ese día. Ofrécele solo "
                "2 o 3, los que mejor calcen con lo que pidió (mañana, tarde o noche). "
                "Si pidió una franja que sí aparece acá, ofrécesela: no digas que no hay."
            )
        return pedido

    if nombre == "agendar_cita":
        f = _fecha(args)
        if isinstance(f, dict):
            return {"ok": False, **f}
        resultado = agenda.agendar(
            neg,
            fecha=f,
            hora=str(args.get("hora", "")),
            servicio=str(args.get("servicio", "")),
            nombre_cliente=str(args.get("nombre_cliente", "Cliente")),
            telefono=telefono,
            profesional_id=args.get("profesional_id") or None,
        )
        if resultado["ok"]:
            cita = resultado["cita"]
            efectos.citas_creadas.append(cita)
            return {
                "ok": True,
                **_cita_para_modelo(cita, neg),
                "direccion": neg.direccion,
                "nota": "Confirma al cliente con día, hora y dirección.",
            }
        return {
            "ok": False,
            "motivo": resultado["motivo"],
            "otros_horarios_ese_dia": resultado.get("alternativas", []),
            "servicios": resultado.get("servicios"),
            "nota": "No confirmes la cita. Ofrécele otro horario.",
        }

    if nombre == "mis_citas":
        citas = agenda.citas_de(neg, telefono)
        if not citas:
            return {"citas": [], "nota": "Este número no tiene citas pendientes."}
        return {"citas": [_cita_para_modelo(c, neg) for c in citas]}

    if nombre == "cancelar_cita":
        resultado = agenda.cancelar(neg, str(args.get("id_cita", "")), telefono)
        if resultado["ok"]:
            efectos.citas_canceladas.append(resultado["cita"])
            salida = {"ok": True, "cancelada": _cita_para_modelo(resultado["cita"], neg),
                      "nota": "Confírmale que quedó cancelada y ofrécele agendar otro día."}
            if resultado.get("aviso_politica"):
                salida["aviso_politica"] = resultado["aviso_politica"]
            return salida
        return {"ok": False, "motivo": resultado["motivo"],
                "nota": "Verifica con mis_citas qué citas tiene este cliente."}

    if nombre == "reprogramar_cita":
        f = _fecha(args, "nueva_fecha")
        if isinstance(f, dict):
            return {"ok": False, **f}
        if f < hoy:
            return {"ok": False, "motivo": "fecha_pasada"}
        resultado = agenda.reprogramar(
            neg,
            id_cita=str(args.get("id_cita", "")),
            telefono=telefono,
            nueva_fecha=f,
            nueva_hora=str(args.get("nueva_hora", "")),
            profesional_id=args.get("profesional_id") or None,
        )
        if resultado["ok"]:
            efectos.citas_reprogramadas.append(resultado["cita"])
            salida = {
                "ok": True,
                "antes": resultado["antes"],
                **_cita_para_modelo(resultado["cita"], neg),
                "direccion": neg.direccion,
                "nota": "Confírmale el nuevo día y hora. La cita anterior ya no existe.",
            }
            if resultado.get("aviso_politica"):
                salida["aviso_politica"] = resultado["aviso_politica"]
            return salida
        return {
            "ok": False,
            "motivo": resultado["motivo"],
            "otros_horarios_ese_dia": resultado.get("alternativas", []),
            "nota": "La cita original sigue en pie. Ofrécele otro horario.",
        }

    if nombre == "derivar_a_humano":
        efectos.derivar = True
        motivo = str(args.get("motivo", ""))
        efectos.motivo_handoff = motivo if motivo in derivacion.MOTIVOS else "otro"
        efectos.resumen_handoff = str(args.get("resumen", "")).strip() or "Sin resumen."
        return {
            "ok": True,
            "nota": (
                "Ya se avisó al encargado. Despídete en un solo mensaje diciendo que en "
                "un momento le escribe una persona del negocio. No sigas preguntando."
            ),
        }

    return {"error": f"herramienta_desconocida: {nombre}"}
