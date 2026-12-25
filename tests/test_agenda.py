import threading

import pytest
from conftest import DOMINGO, FISICA, JUEVES, MIERCOLES, OTRO, SABADO, TEL

from agente import agenda, almacen


def horas(neg, dia, servicio=FISICA):
    return agenda.resumen_huecos(agenda.huecos_libres(neg, dia, servicio))


def agendar(neg, hora="09:00", dia=MIERCOLES, tel=TEL, servicio=FISICA):
    return agenda.agendar(neg, dia, hora, servicio, "Valeria", tel)


def test_ofrece_un_inicio_cada_30_minutos_por_sala(neg):
    huecos = agenda.huecos_libres(neg, MIERCOLES, FISICA)
    assert agenda.resumen_huecos(huecos)[:3] == ["09:00", "09:30", "10:00"]
    assert sum(h.hora == "09:00" for h in huecos) == 2


def test_el_servicio_tiene_que_terminar_antes_del_cierre(neg):
    assert horas(neg, MIERCOLES, "Masaje relajante")[-1] == "19:00"
    assert horas(neg, SABADO, "Masaje relajante")[-1] == "13:00"


def test_dia_cerrado_o_profesional_inexistente_no_tienen_huecos(neg):
    assert horas(neg, DOMINGO) == []
    assert agenda.huecos_libres(neg, MIERCOLES, None, "nadie") == []


def test_hoy_no_ofrece_horas_pasadas_ni_inmediatas(neg):
    # Son las 10:00 y se pide media hora de anticipación.
    assert horas(neg, neg.ahora().date())[0] == "10:30"


def test_dos_salas_dos_citas_y_la_tercera_no_entra(neg):
    a, b, c = agendar(neg), agendar(neg, tel=OTRO), agendar(neg, tel="51900000003")
    assert a["ok"] and b["ok"]
    assert a["cita"]["profesional_id"] != b["cita"]["profesional_id"]
    assert c["ok"] is False and c["motivo"] == "horario_no_disponible" and c["alternativas"]


def test_el_margen_entre_citas_bloquea_el_inicio_siguiente(neg):
    agendar(neg), agendar(neg, tel=OTRO)
    # 09:00 + 45 min + 10 de margen = 09:55, así que 09:30 no y 10:00 sí.
    assert horas(neg, MIERCOLES)[0] == "10:00"


def test_reservas_simultaneas_no_se_pisan(neg):
    """Diez clientes piden la misma hora a la vez: solo entran dos, uno por sala."""
    salida = threading.Barrier(10)
    resultados = []

    def pedir(i):
        salida.wait()
        resultados.append(agendar(neg, tel=f"519000001{i:02d}")["ok"])

    hilos = [threading.Thread(target=pedir, args=(i,)) for i in range(10)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(resultados) == [False] * 8 + [True] * 2


@pytest.mark.parametrize("hora, servicio, motivo", [
    ("25:99", FISICA, "hora_invalida"),
    ("09:00", "Depilación láser", "servicio_desconocido"),
])
def test_rechaza_datos_invalidos(neg, hora, servicio, motivo):
    assert agendar(neg, hora, servicio=servicio)["motivo"] == motivo


def test_un_cliente_solo_ve_y_toca_sus_citas(neg):
    cita = agendar(neg)["cita"]
    assert [c["id"] for c in agenda.citas_de(neg, TEL)] == [cita["id"]]
    assert agenda.citas_de(neg, OTRO) == []
    assert agenda.cancelar(neg, cita["id"], OTRO)["motivo"] == "cita_no_encontrada"
    assert agenda.reprogramar(neg, cita["id"], OTRO, JUEVES, "10:00")["ok"] is False
    assert agenda.confirmar_por_cliente(neg, cita["id"], OTRO)["ok"] is False


def test_reprogramar_mueve_la_misma_cita_y_libera_el_hueco(neg):
    cita = agendar(neg)["cita"]
    agendar(neg, tel=OTRO)
    r = agenda.reprogramar(neg, cita["id"], TEL, JUEVES, "10:00")
    assert r["ok"] and r["cita"]["id"] == cita["id"] and r["cita"]["fecha"] == JUEVES.isoformat()
    assert "miércoles 10 de marzo" in r["antes"]
    assert len(agenda.citas_de(neg, TEL)) == 1
    assert "09:00" in horas(neg, MIERCOLES)


def test_reprogramar_al_propio_horario_es_valido(neg):
    cita = agendar(neg)["cita"]
    assert agenda.reprogramar(neg, cita["id"], TEL, MIERCOLES, "09:00")["ok"]


def test_si_no_se_puede_mover_la_original_sigue_en_pie(neg):
    cita = agendar(neg, "15:00")["cita"]
    agendar(neg, tel=OTRO), agendar(neg, tel="51900000003")
    assert agenda.reprogramar(neg, cita["id"], TEL, MIERCOLES, "09:00")["ok"] is False
    assert almacen.obtener_cita(neg.slug, cita["id"])["hora"] == "15:00"


def test_cancelar(neg):
    cita = agendar(neg)["cita"]
    assert agenda.cancelar(neg, cita["id"], TEL)["cita"]["estado"] == "cancelada"
    assert agenda.citas_de(neg, TEL) == []
    assert agenda.cancelar(neg, cita["id"], TEL)["motivo"] == "cita_ya_cancelada"
    assert agenda.cancelar(neg, "c9999", TEL)["motivo"] == "cita_no_encontrada"


def test_cancelar_con_poca_anticipacion_recuerda_la_politica(neg):
    pronto = agendar(neg, "11:00", dia=neg.ahora().date())["cita"]
    lejos = agendar(neg, "11:00")["cita"]
    assert "2 horas" in agenda.cancelar(neg, pronto["id"], TEL)["aviso_politica"]
    assert "aviso_politica" not in agenda.cancelar(neg, lejos["id"], TEL)
