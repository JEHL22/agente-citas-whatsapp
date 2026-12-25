from datetime import date

import pytest

from agente import negocio

DOS_PROFESIONALES = [
    {"id": "ana", "nombre": "Ana", "servicios": ["Masaje relajante"]},
    {"id": "luis", "nombre": "Luis"},
]


def test_carga_el_archivo_del_negocio(neg):
    assert neg.slug == "fisio-nube-azul"
    assert neg.nombre_corto() == "Fisio Nube Azul"


@pytest.mark.parametrize("dicho, esperado", [
    ("masaje RELAJANTE", "Masaje relajante"),
    ("terapia fisica", "Terapia física"),
    ("descontracturante", "Masaje descontracturante"),
])
def test_encuentra_servicios_mal_escritos(neg, dicho, esperado):
    assert neg.servicio(dicho)["nombre"] == esperado


def test_duracion_por_servicio_y_por_defecto(neg):
    assert neg.duracion_de("Masaje relajante") == 60
    assert neg.duracion_de(None) == 45


@pytest.mark.parametrize("fecha, motivo", [
    (date(2027, 12, 25), "Navidad"),
    (date(2031, 12, 25), "Navidad"),  # "12-25" vale todos los años
    (date(2027, 7, 29), "Fiestas Patrias"),
    (date(2027, 12, 26), None),
])
def test_feriados(neg, fecha, motivo):
    assert neg.esta_bloqueado(neg.lista_profesionales()[0], fecha) == motivo


def test_bloqueo_de_una_sola_vez(neg):
    neg.fechas_bloqueadas = ["2027-03-15"]
    sala = neg.lista_profesionales()[0]
    assert neg.esta_bloqueado(sala, date(2027, 3, 15))
    assert not neg.esta_bloqueado(sala, date(2028, 3, 15))


def test_el_prompt_lleva_los_datos_del_negocio(neg):
    prompt = negocio.system_prompt(neg)
    for dato in (neg.direccion, "S/ 65 · 45 min", "2 horas", "PRIMERO llama a mis_citas", "09/03/2027"):
        assert dato in prompt


def test_el_prompt_no_oculta_que_es_un_asistente(neg):
    prompt = negocio.system_prompt(neg)
    assert "di la verdad: eres el asistente virtual" in prompt


def test_la_fecha_va_al_final_del_prompt(neg):
    """Lo de arriba queda como prefijo estable y el proveedor lo cachea."""
    prompt = negocio.system_prompt(neg)
    assert prompt.index("## Fecha y hora") > prompt.index("## Para agendar necesitas")


def test_solo_pregunta_con_quien_si_el_cliente_elige(neg):
    assert "Quiénes atienden" not in negocio.system_prompt(neg)
    neg.profesionales = DOS_PROFESIONALES
    assert "Quiénes atienden" in negocio.system_prompt(neg)
    assert not neg.profesional("ana").atiende("Terapia física")
    assert neg.profesional("luis").atiende("Terapia física")


def test_un_negocio_inexistente_avisa_claro():
    with pytest.raises(FileNotFoundError, match="No existe"):
        negocio.cargar("no-existe")
