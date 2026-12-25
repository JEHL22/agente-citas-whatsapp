"""Backend Google Calendar: el calendario del dueño es la verdad.

Se leen los eventos del día (no `freebusy`: hace falta el id de cada evento para poder
excluir la propia cita al reprogramar, y ver los de todo el día que bloquean la
jornada). Las citas del bot se crean como eventos con el teléfono en
`extendedProperties`, así se pueden rastrear aunque el dueño las mueva a mano.

Acceso: una service account (GOOGLE_SERVICE_ACCOUNT_JSON) a la que el dueño comparte
su calendario con permiso "Hacer cambios en eventos". El id del calendario va en el
JSON del negocio (`calendar_id`, o uno por profesional).
"""

import logging
from datetime import date, datetime, time, timedelta
from typing import Any

from .. import config
from ..negocio import Negocio, Profesional
from .motor import Intervalo

log = logging.getLogger("agente.agenda.google")

ALCANCE = ["https://www.googleapis.com/auth/calendar"]

_servicio: Any = None


def usar_servicio(servicio: Any) -> None:
    """Para pruebas: inyecta un objeto con la misma forma que el cliente de Google."""
    global _servicio
    _servicio = servicio


def servicio() -> Any:
    global _servicio
    if _servicio is None:
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        if not config.GOOGLE_SERVICE_ACCOUNT_JSON:
            raise RuntimeError("Falta GOOGLE_SERVICE_ACCOUNT_JSON para usar Google Calendar")
        credenciales = service_account.Credentials.from_service_account_file(
            config.GOOGLE_SERVICE_ACCOUNT_JSON, scopes=ALCANCE
        )
        _servicio = build("calendar", "v3", credentials=credenciales, cache_discovery=False)
    return _servicio


class BackendGoogle:
    def __init__(self, neg: Negocio):
        self.neg = neg

    def _calendario(self, prof: Profesional) -> str:
        cal = prof.calendar_id or self.neg.calendar_id
        if not cal:
            raise RuntimeError(
                f"{self.neg.slug}: el profesional '{prof.id}' no tiene calendar_id "
                f"(ni el negocio uno general)."
            )
        return cal

    def ocupados(
        self, prof: Profesional, inicio: datetime, fin: datetime, excluir_cita: dict | None
    ) -> list[Intervalo]:
        excluir_event = (excluir_cita or {}).get("event_id")
        respuesta = (
            servicio()
            .events()
            .list(
                calendarId=self._calendario(prof),
                timeMin=inicio.isoformat(),
                timeMax=fin.isoformat(),
                singleEvents=True,
                orderBy="startTime",
                maxResults=250,
            )
            .execute()
        )
        intervalos: list[Intervalo] = []
        for ev in respuesta.get("items", []):
            if ev.get("status") == "cancelled" or ev.get("transparency") == "transparent":
                continue  # borrado, o marcado "disponible" por el dueño
            if excluir_event and ev.get("id") == excluir_event:
                continue
            intervalo = self._intervalo(ev, inicio.date())
            if intervalo:
                intervalos.append(intervalo)
        return intervalos

    def _intervalo(self, ev: dict[str, Any], dia: date) -> Intervalo | None:
        ini, fin = ev.get("start") or {}, ev.get("end") or {}
        if "dateTime" in ini and "dateTime" in fin:
            return (
                datetime.fromisoformat(ini["dateTime"]).astimezone(self.neg.tz),
                datetime.fromisoformat(fin["dateTime"]).astimezone(self.neg.tz),
            )
        if "date" in ini:
            # Evento de todo el día ("Vacaciones", "Feriado"): bloquea la jornada entera.
            return (
                datetime.combine(dia, time.min, tzinfo=self.neg.tz),
                datetime.combine(dia, time.max, tzinfo=self.neg.tz),
            )
        return None

    def _cuerpo(self, cita: dict, inicio: datetime, fin: datetime) -> dict[str, Any]:
        return {
            "summary": f"{cita['servicio']} — {cita['cliente']}",
            "description": (
                f"Cliente: {cita['cliente']}\nTeléfono: +{cita['telefono']}\n"
                f"Agendado por WhatsApp (cita {cita['id']})."
            ),
            "start": {"dateTime": inicio.isoformat(), "timeZone": self.neg.zona_horaria},
            "end": {"dateTime": fin.isoformat(), "timeZone": self.neg.zona_horaria},
            "extendedProperties": {
                "private": {
                    "telefono": cita["telefono"],
                    "cita_id": cita["id"],
                    "negocio": self.neg.slug,
                }
            },
        }

    def crear_evento(self, prof: Profesional, cita: dict, inicio: datetime, fin: datetime) -> str | None:
        ev = (
            servicio()
            .events()
            .insert(calendarId=self._calendario(prof), body=self._cuerpo(cita, inicio, fin))
            .execute()
        )
        return ev.get("id")

    def mover_evento(self, prof: Profesional, event_id: str, inicio: datetime, fin: datetime) -> None:
        servicio().events().patch(
            calendarId=self._calendario(prof),
            eventId=event_id,
            body={
                "start": {"dateTime": inicio.isoformat(), "timeZone": self.neg.zona_horaria},
                "end": {"dateTime": fin.isoformat(), "timeZone": self.neg.zona_horaria},
            },
        ).execute()

    def borrar_evento(self, prof: Profesional, event_id: str) -> None:
        try:
            servicio().events().delete(calendarId=self._calendario(prof), eventId=event_id).execute()
        except Exception as e:  # el dueño ya lo borró a mano: no es un error nuestro
            if any(c in str(e) for c in ("404", "410", "notFound", "deleted")):
                log.info("Evento %s ya no existía en Google Calendar", event_id)
                return
            raise


def rango_dia(neg: Negocio, dia: date) -> tuple[datetime, datetime]:
    """Útil para listar un día entero en pruebas o diagnósticos."""
    return (
        datetime.combine(dia, time.min, tzinfo=neg.tz),
        datetime.combine(dia + timedelta(days=1), time.min, tzinfo=neg.tz),
    )
