from conftest import OTRO, TEL

from agente import conversaciones


def test_el_chat_sobrevive_a_un_reinicio(neg):
    chat = conversaciones.obtener(neg.slug, TEL, "Valeria")
    assert chat.registrar_entrante("wamid.1")
    chat.historial = [{"role": "user", "content": "hola"}]
    chat.silenciar()
    conversaciones.reiniciar()

    otra_vez = conversaciones.obtener(neg.slug, TEL)
    assert otra_vez is not chat
    assert otra_vez.historial == chat.historial and otra_vez.nombre_perfil == "Valeria"
    assert otra_vez.esta_mudo()
    assert otra_vez.registrar_entrante("wamid.1") is False


def test_ventana_de_24_horas(neg):
    chat = conversaciones.obtener(neg.slug, OTRO)
    assert not chat.en_ventana_24h()
    chat.registrar_entrante("wamid.2")
    assert chat.en_ventana_24h()


def test_recorta_sin_separar_una_llamada_de_su_resultado(neg):
    """Un resultado huérfano hace que el proveedor responda error 400."""
    chat = conversaciones.obtener(neg.slug, TEL)
    for i in range(12):
        chat.historial += [
            {"role": "user", "content": f"mensaje {i}"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": f"t{i}"}]},
            {"role": "tool", "tool_call_id": f"t{i}", "name": "mis_citas", "content": "{}"},
            {"role": "assistant", "content": "listo"},
        ]
    chat.recortar()
    assert len(chat.historial) <= conversaciones.MAX_MENSAJES_HISTORIAL
    assert chat.historial[0]["role"] == "user"
    pedidos = {t["id"] for m in chat.historial for t in m.get("tool_calls", [])}
    assert {m["tool_call_id"] for m in chat.historial if m["role"] == "tool"} == pedidos
