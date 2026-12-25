"""Google Calendar contra un doble en memoria con la forma del cliente oficial."""

from datetime import datetime, timedelta

import pytest
from conftest import FISICA, JUEVES, MIERCOLES, OTRO, TEL

from agente import agenda
from agente.agenda import google

SALA1, SALA2 = "sala1@ejemplo", "sala2@ejemplo"


class Ejecutable:
    def __init__(self, valor):
        self.valor = valor

    def execute(self):
        if isinstance(self.valor, Exception):
            raise self.valor
        return self.valor


class CalendarioFalso:
    def __init__(self):
        self.eventos = {SALA1: {}, SALA2: {}}
        self.llamadas = []

    def events(self):
        return self

    def list(self, calendarId, timeMin, timeMax, **_):
        ini, fin = datetime.fromisoformat(timeMin), datetime.fromisoformat(timeMax)
        return Ejecutable({"items": [
            e for e in self.eventos[calendarId].values()
            if (e["start"].get("date") == ini.date().isoformat() if "date" in e["start"]
                else ini <= datetime.fromisoformat(e["start"]["dateTime"]) < fin)
        ]})

    def insert(self, calendarId, body):
        e = {"id": f"ev{len(self.llamadas)}", "status": "confirmed", **body}
        self.eventos[calendarId][e["id"]] = e
        self.llamadas.append("insert")
        return Ejecutable(e)

    def patch(self, calendarId, eventId, body):
        self.eventos[calendarId][eventId].update(body)
        self.llamadas.append("patch")
        return Ejecutable(self.eventos[calendarId][eventId])

    def delete(self, calendarId, eventId):
        self.llamadas.append("delete")
        if self.eventos[calendarId].pop(eventId, None) is None:
            return Ejecutable(Exception("HttpError 404 notFound"))
        return Ejecutable(None)


@pytest.fixture
def cal(neg):
    falso = CalendarioFalso()
    neg.profesionales[0]["calendar_id"], neg.profesionales[1]["calendar_id"] = SALA1, SALA2
    google.usar_servicio(falso)
    agenda.usar_backend(google.BackendGoogle(neg))
    yield falso
    google.usar_servicio(None)


def ocupar_a_mano(cal, neg, sala, **extra):
    ini = datetime.combine(MIERCOLES, datetime.min.time(), tzinfo=neg.tz).replace(hour=9)
    cal.eventos[sala]["mano"] = {
        "id": "mano", "status": "confirmed", "start": {"dateTime": ini.isoformat()},
        "end": {"dateTime": (ini + timedelta(minutes=45)).isoformat()}, **extra,
    }


def test_respeta_lo_que_el_dueno_agenda_a_mano(neg, cal):
    ocupar_a_mano(cal, neg, SALA1)
    r = agenda.agendar(neg, MIERCOLES, "09:00", FISICA, "Valeria", TEL)
    assert r["cita"]["profesional_id"] == "sala2"
    assert agenda.agendar(neg, MIERCOLES, "09:00", FISICA, "Marco", OTRO)["ok"] is False


def test_ignora_eventos_marcados_como_disponible(neg, cal):
    ocupar_a_mano(cal, neg, SALA1, transparency="transparent")
    assert sum(h.hora == "09:00" for h in agenda.huecos_libres(neg, MIERCOLES, FISICA)) == 2


def test_un_evento_de_todo_el_dia_bloquea_la_sala(neg, cal):
    cal.eventos[SALA2]["vacaciones"] = {"id": "vacaciones", "start": {"date": JUEVES.isoformat()}, "end": {}}
    huecos = agenda.huecos_libres(neg, JUEVES, FISICA)
    assert huecos and all(h.profesional_id == "sala1" for h in huecos)


def test_crear_mover_y_borrar_el_evento(neg, cal):
    cita = agenda.agendar(neg, MIERCOLES, "09:00", FISICA, "Valeria", TEL)["cita"]
    evento = cal.eventos[SALA1][cita["event_id"]]
    assert evento["extendedProperties"]["private"] == {
        "telefono": TEL, "cita_id": cita["id"], "negocio": neg.slug}
    assert evento["start"]["dateTime"] == "2027-03-10T09:00:00-05:00"

    agenda.reprogramar(neg, cita["id"], TEL, JUEVES, "11:00")
    assert evento["start"]["dateTime"] == "2027-03-11T11:00:00-05:00"
    agenda.cancelar(neg, cita["id"], TEL)
    assert cal.eventos[SALA1] == {} and cal.llamadas == ["insert", "patch", "delete"]


def test_si_el_dueno_ya_borro_el_evento_igual_se_cancela(neg, cal):
    cita = agenda.agendar(neg, MIERCOLES, "09:00", FISICA, "Valeria", TEL)["cita"]
    cal.eventos[SALA1].clear()
    assert agenda.cancelar(neg, cita["id"], TEL)["ok"]
