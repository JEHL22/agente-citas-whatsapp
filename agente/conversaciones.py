"""Estado por chat: historial, ventana de 24 h, deduplicación y silencio por handoff.

Vive en SQLite (`almacen`) con una caché en memoria: reiniciar el proceso no corta
las conversaciones a medias ni deja pasar un mensaje repetido.
"""

import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from . import almacen, config

# Cuántos mensajes del historial se mandan al modelo. Más contexto = más tokens por
# mensaje, y aquí cada respuesta debe salir barata.
MAX_MENSAJES_HISTORIAL = 24


@dataclass
class Chat:
    slug: str
    telefono: str
    nombre_perfil: str = ""
    historial: list[dict[str, Any]] = field(default_factory=list)
    ultimo_mensaje_cliente: datetime | None = None
    mudo_hasta: datetime | None = None
    # Dos mensajes seguidos del mismo cliente llegan en hilos distintos: sin esto se
    # mezclarían en el historial y el bot contestaría a medias.
    candado: Any = field(default_factory=threading.RLock, repr=False, compare=False)

    def en_ventana_24h(self) -> bool:
        """Si es False, escribirle texto libre da error 131047: toca plantilla."""
        if self.ultimo_mensaje_cliente is None:
            return False
        limite = timedelta(minutes=config.MINUTOS_VENTANA_24H)
        return _ahora() - self.ultimo_mensaje_cliente < limite

    def esta_mudo(self) -> bool:
        return self.mudo_hasta is not None and _ahora() < self.mudo_hasta

    def silenciar(self, minutos: int = config.MINUTOS_SILENCIO_TRAS_HANDOFF) -> None:
        self.mudo_hasta = _ahora() + timedelta(minutes=minutos)
        guardar(self)

    def reactivar(self) -> None:
        self.mudo_hasta = None
        guardar(self)

    def registrar_entrante(self, id_mensaje: str) -> bool:
        """False si ese wamid ya se procesó (Meta reintenta entregas)."""
        if id_mensaje and not almacen.registrar_mensaje_visto(self.slug, id_mensaje):
            return False
        self.ultimo_mensaje_cliente = _ahora()
        guardar(self)
        return True

    def recortar(self) -> None:
        """Deja el historial en un tamaño sano sin partir pares llamada/resultado.

        Solo se corta en un mensaje del cliente: si se cortara en medio, quedaría un
        `tool` huérfano sin el `assistant` que lo pidió y el proveedor da error 400.
        """
        if len(self.historial) <= MAX_MENSAJES_HISTORIAL:
            return
        for i in range(len(self.historial) - MAX_MENSAJES_HISTORIAL, len(self.historial)):
            if _es_mensaje_de_texto_del_cliente(self.historial[i]):
                self.historial = self.historial[i:]
                return


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _es_mensaje_de_texto_del_cliente(mensaje: dict[str, Any]) -> bool:
    """Un mensaje escrito por la persona, no un resultado de herramienta."""
    return mensaje.get("role") == "user" and "tool_call_id" not in mensaje


_cache: dict[tuple[str, str], Chat] = {}
_lock = threading.Lock()


def _de_iso(txt: str | None) -> datetime | None:
    return datetime.fromisoformat(txt) if txt else None


def obtener(slug: str, telefono: str, nombre_perfil: str = "") -> Chat:
    clave = (slug, telefono)
    with _lock:
        chat = _cache.get(clave)
        if chat is None:
            fila = almacen.cargar_chat(slug, telefono)
            if fila:
                chat = Chat(
                    slug=slug,
                    telefono=telefono,
                    nombre_perfil=fila.get("nombre_perfil") or "",
                    historial=fila.get("historial") or [],
                    ultimo_mensaje_cliente=_de_iso(fila.get("ultimo_mensaje_cliente")),
                    mudo_hasta=_de_iso(fila.get("mudo_hasta")),
                )
            else:
                chat = Chat(slug=slug, telefono=telefono)
            _cache[clave] = chat
        if nombre_perfil:
            chat.nombre_perfil = nombre_perfil
        return chat


def guardar(chat: Chat) -> None:
    almacen.guardar_chat(
        chat.slug,
        {
            "telefono": chat.telefono,
            "nombre_perfil": chat.nombre_perfil,
            "historial": chat.historial,
            "ultimo_mensaje_cliente": (
                chat.ultimo_mensaje_cliente.isoformat() if chat.ultimo_mensaje_cliente else None
            ),
            "mudo_hasta": chat.mudo_hasta.isoformat() if chat.mudo_hasta else None,
        },
    )


def reiniciar() -> None:
    """Para las pruebas y el simulador: vacía la caché (no la base)."""
    with _lock:
        _cache.clear()
