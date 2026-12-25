"""Motor de agenda: genera huecos y opera citas sobre un backend de ocupados.

Los huecos se generan, no se guardan: para cada profesional se recorre su horario del
día en pasos de `intervalo_huecos_min` y se descarta todo lo que choque con un
ocupado (más el buffer), lo que ya pasó, y lo que está dentro de la anticipación mínima.
"""

import logging
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol

from .. import almacen, config
from ..negocio import DIAS_BONITOS, DIAS_ES, Negocio, Profesional

log = logging.getLogger("agente.agenda")

# Una sola operación de escritura a la vez por proceso: el "check-and-insert" de
# agendar/reprogramar relee el backend y escribe sin que otro turno se meta en medio.
_lock = threading.RLock()

Intervalo = tuple[datetime, datetime]


class Backend(Protocol):
    def ocupados(
        self, prof: Profesional, inicio: datetime, fin: datetime, excluir_cita: dict | None
    ) -> list[Intervalo]: ...

    def crear_evento(self, prof: Profesional, cita: dict, inicio: datetime, fin: datetime) -> str | None: ...

    def mover_evento(self, prof: Profesional, event_id: str, inicio: datetime, fin: datetime) -> None: ...

    def borrar_evento(self, prof: Profesional, event_id: str) -> None: ...


_backend_forzado: Backend | None = None
_backends: dict[str, Backend] = {}


def usar_backend(backend: Backend | None) -> None:
    """Para pruebas: fuerza un backend en vez del que dice la config."""
    global _backend_forzado
    _backend_forzado = backend
    _backends.clear()


def _backend(neg: Negocio) -> Backend:
    if _backend_forzado is not None:
        return _backend_forzado
    b = _backends.get(neg.slug)
    if b is None:
        if config.AGENDA_BACKEND == "google":
            from .google import BackendGoogle

            b = BackendGoogle(neg)
        else:
            from .local import BackendLocal

            b = BackendLocal(neg)
        _backends[neg.slug] = b
    return b


# --- formato ---------------------------------------------------------------------


def _hhmm(t: time) -> str:
    return t.strftime("%H:%M")


def _parse_hora(txt: str) -> time:
    return datetime.strptime(txt.strip(), "%H:%M").time()


def formato_amigable(fecha: date, hora: str) -> str:
    """2026-09-06 + 15:30 -> "sábado 6 de septiembre a las 3:30 pm"."""
    meses = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
    dia_semana = DIAS_BONITOS[DIAS_ES[fecha.weekday()]]
    h = _parse_hora(hora)
    sufijo = "am" if h.hour < 12 else "pm"
    hora12 = h.hour % 12 or 12
    hora_txt = f"{hora12}:{h.minute:02d} {sufijo}" if h.minute else f"{hora12} {sufijo}"
    return f"{dia_semana} {fecha.day} de {meses[fecha.month - 1]} a las {hora_txt}"


def inicio_de(neg: Negocio, cita: dict[str, Any]) -> datetime:
    return datetime.combine(
        date.fromisoformat(cita["fecha"]), _parse_hora(cita["hora"]), tzinfo=neg.tz
    )


def _decorar(neg: Negocio, cita: dict[str, Any]) -> dict[str, Any]:
    """Le agrega a la cita lo que el modelo necesita para hablar de ella."""
    prof = neg.profesional(cita["profesional_id"])
    cita = dict(cita)
    cita["cuando_texto"] = formato_amigable(date.fromisoformat(cita["fecha"]), cita["hora"])
    cita["profesional"] = prof.nombre if prof else cita["profesional_id"]
    return cita


# --- huecos ----------------------------------------------------------------------


@dataclass(frozen=True)
class Hueco:
    hora: str
    profesional_id: str


def _choca(inicio: datetime, fin: datetime, ocupados: list[Intervalo], buffer: timedelta) -> bool:
    for o_ini, o_fin in ocupados:
        if inicio < o_fin + buffer and fin > o_ini - buffer:
            return True
    return False


def _huecos_de(
    neg: Negocio,
    prof: Profesional,
    fecha: date,
    duracion_min: int,
    excluir_cita: dict | None,
) -> list[str]:
    if neg.esta_bloqueado(prof, fecha):
        return []
    rango = neg.horario_de(prof, fecha)
    if not rango:
        return []
    apertura, cierre = _parse_hora(rango[0]), _parse_hora(rango[1])
    dia_ini = datetime.combine(fecha, apertura, tzinfo=neg.tz)
    dia_fin = datetime.combine(fecha, cierre, tzinfo=neg.tz)

    ocupados = _backend(neg).ocupados(prof, dia_ini, dia_fin, excluir_cita)
    duracion = timedelta(minutes=duracion_min)
    buffer = timedelta(minutes=neg.buffer_min)
    paso = timedelta(minutes=neg.intervalo_huecos_min or duracion_min)
    minimo = neg.ahora() + timedelta(minutes=neg.anticipacion_min)

    libres: list[str] = []
    inicio = dia_ini
    while inicio + duracion <= dia_fin:
        if inicio >= minimo and not _choca(inicio, inicio + duracion, ocupados, buffer):
            libres.append(_hhmm(inicio.time()))
        inicio += paso
    return libres


def _profesionales_para(neg: Negocio, servicio: str | None, profesional_id: str | None) -> list[Profesional]:
    if profesional_id:
        p = neg.profesional(profesional_id)
        return [p] if p else []
    return [p for p in neg.lista_profesionales() if not servicio or p.atiende(servicio)]


def huecos_libres(
    neg: Negocio,
    fecha: date,
    servicio: str | None = None,
    profesional_id: str | None = None,
    excluir_cita: dict | None = None,
) -> list[Hueco]:
    """Huecos libres ese día, por profesional, ordenados por hora."""
    duracion = neg.duracion_de(servicio)
    huecos: list[Hueco] = []
    for prof in _profesionales_para(neg, servicio, profesional_id):
        for hora in _huecos_de(neg, prof, fecha, duracion, excluir_cita):
            huecos.append(Hueco(hora, prof.id))
    return sorted(huecos, key=lambda h: h.hora)


def resumen_huecos(huecos: list[Hueco]) -> list[str]:
    """Las horas distintas, sin repetir aunque atiendan varios."""
    vistas: list[str] = []
    for h in huecos:
        if h.hora not in vistas:
            vistas.append(h.hora)
    return vistas


# --- operaciones -----------------------------------------------------------------


def agendar(
    neg: Negocio,
    fecha: date,
    hora: str,
    servicio: str,
    nombre_cliente: str,
    telefono: str,
    profesional_id: str | None = None,
) -> dict[str, Any]:
    """Registra la cita. Devuelve {ok: bool, ...}; nunca lanza por hueco ocupado."""
    serv = neg.servicio(servicio)
    if serv is None:
        return {"ok": False, "motivo": "servicio_desconocido",
                "servicios": [s["nombre"] for s in neg.servicios]}
    try:
        hora = _hhmm(_parse_hora(hora))
    except ValueError:
        return {"ok": False, "motivo": "hora_invalida", "formato_esperado": "HH:MM"}

    with _lock:
        # Se relee el backend justo antes de escribir: es el "check-and-insert" que
        # evita que dos chats simultáneos tomen el mismo hueco.
        candidatos = [
            h for h in huecos_libres(neg, fecha, serv["nombre"], profesional_id) if h.hora == hora
        ]
        if not candidatos:
            alternativas = resumen_huecos(huecos_libres(neg, fecha, serv["nombre"], profesional_id))
            return {"ok": False, "motivo": "horario_no_disponible", "alternativas": alternativas[:4]}

        prof = neg.profesional(candidatos[0].profesional_id)
        assert prof is not None
        duracion = neg.duracion_de(serv["nombre"])
        inicio = datetime.combine(fecha, _parse_hora(hora), tzinfo=neg.tz)
        fin = inicio + timedelta(minutes=duracion)

        cita = {
            "id": almacen.nuevo_id_cita(neg.slug),
            "profesional_id": prof.id,
            "servicio": serv["nombre"],
            "fecha": fecha.isoformat(),
            "hora": hora,
            "duracion_min": duracion,
            "cliente": nombre_cliente.strip() or "Cliente",
            "telefono": telefono,
            "estado": "confirmada",
            "calendar_id": prof.calendar_id or neg.calendar_id or None,
        }
        cita["event_id"] = _backend(neg).crear_evento(prof, cita, inicio, fin)
        guardada = almacen.insertar_cita(neg.slug, cita)

    log.info("Cita %s: %s %s %s (%s)", guardada["id"], guardada["fecha"], guardada["hora"],
             guardada["cliente"], prof.nombre)
    return {"ok": True, "cita": _decorar(neg, guardada)}


def _cita_del_cliente(neg: Negocio, id_cita: str, telefono: str) -> tuple[dict | None, str | None]:
    cita = almacen.obtener_cita(neg.slug, (id_cita or "").strip().lower())
    if cita is None:
        return None, "cita_no_encontrada"
    if cita["telefono"] != telefono:
        # Un cliente solo toca sus propias citas, diga lo que diga el modelo.
        return None, "cita_no_encontrada"
    if cita["estado"] != "confirmada":
        return None, "cita_ya_cancelada"
    if inicio_de(neg, cita) < neg.ahora():
        return None, "cita_ya_paso"
    return cita, None


def _aviso_politica(neg: Negocio, cita: dict[str, Any]) -> str | None:
    horas_min = (neg.politica_cancelacion or {}).get("horas_minimas")
    if not horas_min:
        return None
    faltan = inicio_de(neg, cita) - neg.ahora()
    if faltan < timedelta(hours=float(horas_min)):
        return (neg.politica_cancelacion.get("texto")
                or f"La política pide avisar con {horas_min} h de anticipación.")
    return None


def citas_de(neg: Negocio, telefono: str) -> list[dict[str, Any]]:
    hoy = neg.ahora().date().isoformat()
    citas = almacen.citas_activas_de(neg.slug, telefono, hoy)
    return [_decorar(neg, c) for c in citas if inicio_de(neg, c) >= neg.ahora()]


def cancelar(neg: Negocio, id_cita: str, telefono: str, por: str = "cliente") -> dict[str, Any]:
    cita, error = _cita_del_cliente(neg, id_cita, telefono)
    if error:
        return {"ok": False, "motivo": error}
    assert cita is not None

    aviso = _aviso_politica(neg, cita)
    prof = neg.profesional(cita["profesional_id"])
    with _lock:
        if cita.get("event_id") and prof is not None:
            _backend(neg).borrar_evento(prof, cita["event_id"])
        actualizada = almacen.actualizar_cita(
            neg.slug, cita["id"], estado="cancelada",
            cancelada_en=neg.ahora().isoformat(timespec="seconds"), cancelada_por=por,
        )
    log.info("Cita %s cancelada por %s", cita["id"], por)
    resultado: dict[str, Any] = {"ok": True, "cita": _decorar(neg, actualizada)}
    if aviso:
        resultado["aviso_politica"] = aviso
    return resultado


def reprogramar(
    neg: Negocio,
    id_cita: str,
    telefono: str,
    nueva_fecha: date,
    nueva_hora: str,
    profesional_id: str | None = None,
) -> dict[str, Any]:
    cita, error = _cita_del_cliente(neg, id_cita, telefono)
    if error:
        return {"ok": False, "motivo": error}
    assert cita is not None
    try:
        nueva_hora = _hhmm(_parse_hora(nueva_hora))
    except ValueError:
        return {"ok": False, "motivo": "hora_invalida", "formato_esperado": "HH:MM"}

    aviso = _aviso_politica(neg, cita)
    servicio = cita["servicio"]

    with _lock:
        # Se prefiere el mismo profesional; si no puede, cualquiera que atienda el servicio.
        preferido = profesional_id or cita["profesional_id"]
        huecos = [h for h in huecos_libres(neg, nueva_fecha, servicio, preferido, excluir_cita=cita)
                  if h.hora == nueva_hora]
        if not huecos and not profesional_id:
            huecos = [h for h in huecos_libres(neg, nueva_fecha, servicio, None, excluir_cita=cita)
                      if h.hora == nueva_hora]
        if not huecos:
            alternativas = resumen_huecos(
                huecos_libres(neg, nueva_fecha, servicio, profesional_id, excluir_cita=cita)
            )
            return {"ok": False, "motivo": "horario_no_disponible", "alternativas": alternativas[:4]}

        nuevo_prof = neg.profesional(huecos[0].profesional_id)
        assert nuevo_prof is not None
        viejo_prof = neg.profesional(cita["profesional_id"])
        inicio = datetime.combine(nueva_fecha, _parse_hora(nueva_hora), tzinfo=neg.tz)
        fin = inicio + timedelta(minutes=int(cita["duracion_min"]))

        backend = _backend(neg)
        event_id = cita.get("event_id")
        if event_id and viejo_prof is not None:
            if nuevo_prof.id == viejo_prof.id:
                backend.mover_evento(nuevo_prof, event_id, inicio, fin)
            else:
                # Cambia de calendario: no hay "mover entre calendarios", se recrea.
                backend.borrar_evento(viejo_prof, event_id)
                event_id = backend.crear_evento(nuevo_prof, cita, inicio, fin)
        elif not event_id:
            event_id = backend.crear_evento(nuevo_prof, cita, inicio, fin)

        actualizada = almacen.actualizar_cita(
            neg.slug, cita["id"],
            fecha=nueva_fecha.isoformat(), hora=nueva_hora, profesional_id=nuevo_prof.id,
            event_id=event_id, calendar_id=nuevo_prof.calendar_id or neg.calendar_id or None,
            confirmada_por_cliente=0, rec_24h_enviado=0, rec_2h_enviado=0,
        )

    log.info("Cita %s reprogramada a %s %s (%s)", cita["id"], nueva_fecha, nueva_hora, nuevo_prof.nombre)
    resultado: dict[str, Any] = {
        "ok": True,
        "cita": _decorar(neg, actualizada),
        "antes": formato_amigable(date.fromisoformat(cita["fecha"]), cita["hora"]),
    }
    if aviso:
        resultado["aviso_politica"] = aviso
    return resultado


def confirmar_por_cliente(neg: Negocio, id_cita: str, telefono: str) -> dict[str, Any]:
    cita, error = _cita_del_cliente(neg, id_cita, telefono)
    if error:
        return {"ok": False, "motivo": error}
    assert cita is not None
    actualizada = almacen.actualizar_cita(neg.slug, cita["id"], confirmada_por_cliente=1)
    return {"ok": True, "cita": _decorar(neg, actualizada)}
