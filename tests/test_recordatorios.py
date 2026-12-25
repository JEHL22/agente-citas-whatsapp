from datetime import timedelta

import pytest
from conftest import TEL

import recordatorios
from agente import almacen


@pytest.fixture
def cita(neg):
    def _cita(**faltan):
        cuando = neg.ahora() + timedelta(**faltan)
        return almacen.insertar_cita(neg.slug, {
            "id": almacen.nuevo_id_cita(neg.slug), "profesional_id": "sala1", "servicio": "Masaje relajante",
            "fecha": cuando.date().isoformat(), "hora": cuando.strftime("%H:%M"), "duracion_min": 60,
            "cliente": "Valeria", "telefono": TEL})
    return _cita


@pytest.mark.parametrize("faltan, tipos", [
    ({"hours": 20}, ["24h"]), ({"minutes": 90}, ["2h"]), ({"minutes": 5}, []), ({"days": 5}, []),
])
def test_a_cada_cita_le_toca_su_aviso(neg, cita, faltan, tipos):
    cita(**faltan)
    assert [t for t, _ in recordatorios.pendientes(neg)] == tipos


def test_enviar_no_repite(neg, cita, enviados, monkeypatch):
    cita(hours=20)
    monkeypatch.setattr("sys.argv", ["recordatorios.py", "--enviar"])
    assert recordatorios.main() == 0 and recordatorios.main() == 0
    assert len(enviados) == 1 and enviados[0]["template"]["name"] == "recordatorio_cita_24h"


def test_sin_enviar_solo_lista(neg, cita, enviados, monkeypatch, capsys):
    cita(hours=20)
    monkeypatch.setattr("sys.argv", ["recordatorios.py"])
    recordatorios.main()
    assert enviados == [] and "Valeria" in capsys.readouterr().out
