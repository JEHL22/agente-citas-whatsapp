import json

import pytest
from conftest import FISICA, JUEVES, MIERCOLES, TEL

from agente import agenda, herramientas


@pytest.fixture
def usar(neg):
    efectos = herramientas.Efectos()

    def _usar(nombre, **args):
        return herramientas.ejecutar(neg, nombre, args, TEL, efectos)

    _usar.efectos = efectos
    return _usar


def test_seis_herramientas_en_formato_estandar(neg):
    defs = json.loads(json.dumps(herramientas.definiciones(neg)))
    assert [d["function"]["name"] for d in defs] == [
        "consultar_disponibilidad", "agendar_cita", "mis_citas",
        "cancelar_cita", "reprogramar_cita", "derivar_a_humano"]
    assert all(d["type"] == "function" and d["function"]["parameters"]["type"] == "object" for d in defs)


def test_elegir_profesional_solo_si_el_negocio_lo_permite(neg):
    def campos():
        return herramientas.definiciones(neg)[1]["function"]["parameters"]["properties"]

    assert "profesional_id" not in campos()
    neg.profesionales = [{"id": "ana", "nombre": "Ana"}, {"id": "luis", "nombre": "Luis"}]
    assert campos()["profesional_id"]["enum"] == ["ana", "luis"]


def test_el_modelo_ve_el_dia_completo(neg, usar):
    """Con la lista recortada a la mañana, le decía al cliente que no había tarde."""
    vistas = usar("consultar_disponibilidad", fecha=MIERCOLES.isoformat(), servicio=FISICA)["horarios_libres"]
    reales = agenda.resumen_huecos(agenda.huecos_libres(neg, MIERCOLES, FISICA))
    assert (vistas[0], vistas[-1]) == (reales[0], reales[-1])
    assert len(vistas) <= herramientas.MAX_HORARIOS_MOSTRADOS


def test_al_recortar_conserva_la_primera_y_la_ultima_hora():
    muestra = herramientas._muestra_pareja([f"{h:02d}:00" for h in range(24)], 5)
    assert len(muestra) == 5 and (muestra[0], muestra[-1]) == ("00:00", "23:00")


@pytest.mark.parametrize("args, error", [
    ({"fecha": "2027-03-08"}, "fecha_pasada"),
    ({"fecha": "mañana"}, "fecha_invalida"),
    ({"fecha": "2027-03-10", "servicio": "tatuaje"}, "servicio_desconocido"),
])
def test_consulta_con_datos_malos(usar, args, error):
    assert usar("consultar_disponibilidad", **args)["error"] == error


def test_un_feriado_explica_el_motivo_y_da_alternativas(usar):
    r = usar("consultar_disponibilidad", fecha="2027-12-25")
    assert r["motivo_cerrado"] == "Navidad" and len(r["dias_alternativos"]) == 2


def test_ciclo_completo_de_una_cita(neg, usar):
    creada = usar("agendar_cita", fecha=MIERCOLES.isoformat(), hora="09:00", nombre_cliente="Rosa", servicio=FISICA)
    assert creada["ok"] and creada["direccion"] == neg.direccion
    assert usar("mis_citas")["citas"][0]["id_cita"] == creada["id_cita"]

    pasado = usar("reprogramar_cita", id_cita=creada["id_cita"], nueva_fecha="2027-03-01", nueva_hora="10:00")
    assert pasado["motivo"] == "fecha_pasada"
    assert usar("reprogramar_cita", id_cita=creada["id_cita"], nueva_fecha=JUEVES.isoformat(), nueva_hora="10:00")["ok"]
    assert usar("cancelar_cita", id_cita=creada["id_cita"])["ok"]
    assert usar("mis_citas")["citas"] == []
    e = usar.efectos
    assert [len(x) for x in (e.citas_creadas, e.citas_reprogramadas, e.citas_canceladas)] == [1, 1, 1]


def test_herramienta_inventada_por_el_modelo(usar):
    assert "herramienta_desconocida" in usar("borrar_todo")["error"]
