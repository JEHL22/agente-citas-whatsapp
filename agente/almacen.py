"""Estado persistente del negocio en SQLite (datos/<slug>.sqlite).

Guarda lo que Google Calendar no guarda bien y lo que no puede vivir en memoria:
- las citas con teléfono, id del evento y estado de recordatorios/confirmación;
- el estado de cada chat (historial, ventana de 24 h, silencio por handoff);
- las derivaciones a una persona, con su motivo;
- los ids de mensajes ya procesados (Meta reintenta entregas).

Un archivo por negocio, sin servidor, sin dependencias: para un consultorio sobra.
"""

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from . import config

_lock = threading.RLock()
_conexiones: dict[str, sqlite3.Connection] = {}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS citas (
    id TEXT PRIMARY KEY,
    negocio TEXT NOT NULL,
    profesional_id TEXT NOT NULL,
    servicio TEXT NOT NULL,
    fecha TEXT NOT NULL,
    hora TEXT NOT NULL,
    duracion_min INTEGER NOT NULL,
    cliente TEXT NOT NULL,
    telefono TEXT NOT NULL,
    estado TEXT NOT NULL,
    event_id TEXT,
    calendar_id TEXT,
    creada TEXT NOT NULL,
    actualizada TEXT NOT NULL,
    confirmada_por_cliente INTEGER NOT NULL DEFAULT 0,
    rec_24h_enviado INTEGER NOT NULL DEFAULT 0,
    rec_2h_enviado INTEGER NOT NULL DEFAULT 0,
    cancelada_en TEXT,
    cancelada_por TEXT
);
CREATE INDEX IF NOT EXISTS citas_fecha ON citas (fecha, profesional_id, estado);
CREATE INDEX IF NOT EXISTS citas_telefono ON citas (telefono, estado);

CREATE TABLE IF NOT EXISTS chats (
    telefono TEXT PRIMARY KEY,
    nombre_perfil TEXT NOT NULL DEFAULT '',
    historial TEXT NOT NULL DEFAULT '[]',
    ultimo_mensaje_cliente TEXT,
    mudo_hasta TEXT
);

CREATE TABLE IF NOT EXISTS derivaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telefono TEXT NOT NULL,
    nombre TEXT NOT NULL DEFAULT '',
    motivo TEXT NOT NULL,
    resumen TEXT NOT NULL,
    creada TEXT NOT NULL,
    avisado INTEGER NOT NULL DEFAULT 0,
    atendida INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS mensajes_vistos (
    id TEXT PRIMARY KEY,
    visto_en TEXT NOT NULL
);
"""


def _ruta(slug: str):
    config.DIR_DATOS.mkdir(exist_ok=True)
    return config.DIR_DATOS / f"{slug}.sqlite"


def conexion(slug: str) -> sqlite3.Connection:
    ruta = str(_ruta(slug))
    with _lock:
        con = _conexiones.get(ruta)
        if con is None:
            con = sqlite3.connect(ruta, check_same_thread=False, isolation_level=None)
            con.row_factory = sqlite3.Row
            con.execute("PRAGMA journal_mode=WAL")
            con.execute("PRAGMA busy_timeout=5000")
            con.executescript(ESQUEMA)
            _conexiones[ruta] = con
        return con


def cerrar_todo() -> None:
    """Para las pruebas: suelta los archivos temporales."""
    with _lock:
        for con in _conexiones.values():
            con.close()
        _conexiones.clear()


def _ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- citas -----------------------------------------------------------------------


def _fila_a_dict(fila: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(fila) if fila is not None else None


def nuevo_id_cita(slug: str) -> str:
    con = conexion(slug)
    with _lock:
        fila = con.execute(
            "SELECT COALESCE(MAX(CAST(SUBSTR(id, 2) AS INTEGER)), 0) + 1 AS n FROM citas"
        ).fetchone()
        return f"c{fila['n']:04d}"


def insertar_cita(slug: str, cita: dict[str, Any]) -> dict[str, Any]:
    con = conexion(slug)
    ahora = _ahora_iso()
    registro = {
        "id": cita["id"],
        "negocio": slug,
        "profesional_id": cita["profesional_id"],
        "servicio": cita["servicio"],
        "fecha": cita["fecha"],
        "hora": cita["hora"],
        "duracion_min": int(cita["duracion_min"]),
        "cliente": cita["cliente"],
        "telefono": cita["telefono"],
        "estado": cita.get("estado", "confirmada"),
        "event_id": cita.get("event_id"),
        "calendar_id": cita.get("calendar_id"),
        "creada": ahora,
        "actualizada": ahora,
    }
    with _lock:
        con.execute(
            """INSERT INTO citas (id, negocio, profesional_id, servicio, fecha, hora,
                   duracion_min, cliente, telefono, estado, event_id, calendar_id,
                   creada, actualizada)
               VALUES (:id, :negocio, :profesional_id, :servicio, :fecha, :hora,
                   :duracion_min, :cliente, :telefono, :estado, :event_id, :calendar_id,
                   :creada, :actualizada)""",
            registro,
        )
    return obtener_cita(slug, cita["id"])  # type: ignore[return-value]


def actualizar_cita(slug: str, id_cita: str, **campos: Any) -> dict[str, Any] | None:
    if not campos:
        return obtener_cita(slug, id_cita)
    campos["actualizada"] = _ahora_iso()
    asignaciones = ", ".join(f"{k} = :{k}" for k in campos)
    con = conexion(slug)
    with _lock:
        con.execute(f"UPDATE citas SET {asignaciones} WHERE id = :id", {**campos, "id": id_cita})
    return obtener_cita(slug, id_cita)


def obtener_cita(slug: str, id_cita: str) -> dict[str, Any] | None:
    con = conexion(slug)
    with _lock:
        return _fila_a_dict(con.execute("SELECT * FROM citas WHERE id = ?", (id_cita,)).fetchone())


def citas_en_fecha(slug: str, fecha: str, profesional_id: str | None = None) -> list[dict[str, Any]]:
    con = conexion(slug)
    sql = "SELECT * FROM citas WHERE fecha = ? AND estado = 'confirmada'"
    params: list[Any] = [fecha]
    if profesional_id:
        sql += " AND profesional_id = ?"
        params.append(profesional_id)
    with _lock:
        return [dict(f) for f in con.execute(sql + " ORDER BY hora", params).fetchall()]


def citas_activas_de(slug: str, telefono: str, desde_fecha: str) -> list[dict[str, Any]]:
    """Citas confirmadas de ese teléfono a partir de hoy (para "mis citas")."""
    con = conexion(slug)
    with _lock:
        filas = con.execute(
            """SELECT * FROM citas WHERE telefono = ? AND estado = 'confirmada'
               AND fecha >= ? ORDER BY fecha, hora""",
            (telefono, desde_fecha),
        ).fetchall()
    return [dict(f) for f in filas]


def citas_entre(slug: str, fecha_desde: str, fecha_hasta: str) -> list[dict[str, Any]]:
    con = conexion(slug)
    with _lock:
        filas = con.execute(
            """SELECT * FROM citas WHERE estado = 'confirmada'
               AND fecha BETWEEN ? AND ? ORDER BY fecha, hora""",
            (fecha_desde, fecha_hasta),
        ).fetchall()
    return [dict(f) for f in filas]


# --- chats -----------------------------------------------------------------------


def cargar_chat(slug: str, telefono: str) -> dict[str, Any] | None:
    con = conexion(slug)
    with _lock:
        fila = con.execute("SELECT * FROM chats WHERE telefono = ?", (telefono,)).fetchone()
    if fila is None:
        return None
    d = dict(fila)
    d["historial"] = json.loads(d["historial"] or "[]")
    return d


def guardar_chat(slug: str, chat: dict[str, Any]) -> None:
    con = conexion(slug)
    with _lock:
        con.execute(
            """INSERT INTO chats (telefono, nombre_perfil, historial, ultimo_mensaje_cliente, mudo_hasta)
               VALUES (:telefono, :nombre_perfil, :historial, :ultimo_mensaje_cliente, :mudo_hasta)
               ON CONFLICT(telefono) DO UPDATE SET
                   nombre_perfil = excluded.nombre_perfil,
                   historial = excluded.historial,
                   ultimo_mensaje_cliente = excluded.ultimo_mensaje_cliente,
                   mudo_hasta = excluded.mudo_hasta""",
            {
                "telefono": chat["telefono"],
                "nombre_perfil": chat.get("nombre_perfil", ""),
                "historial": json.dumps(chat.get("historial", []), ensure_ascii=False),
                "ultimo_mensaje_cliente": chat.get("ultimo_mensaje_cliente"),
                "mudo_hasta": chat.get("mudo_hasta"),
            },
        )


# --- derivaciones ----------------------------------------------------------------


def registrar_derivacion(slug: str, telefono: str, nombre: str, motivo: str, resumen: str) -> int:
    """Queda escrita antes de avisar: si el aviso al dueño falla, el caso no se pierde."""
    con = conexion(slug)
    with _lock:
        cur = con.execute(
            """INSERT INTO derivaciones (telefono, nombre, motivo, resumen, creada)
               VALUES (?, ?, ?, ?, ?)""",
            (telefono, nombre, motivo, resumen, _ahora_iso()),
        )
        return int(cur.lastrowid or 0)


def marcar_avisado(slug: str, id_derivacion: int) -> None:
    con = conexion(slug)
    with _lock:
        con.execute("UPDATE derivaciones SET avisado = 1 WHERE id = ?", (id_derivacion,))


def cerrar_derivaciones(slug: str, telefono: str) -> None:
    con = conexion(slug)
    with _lock:
        con.execute("UPDATE derivaciones SET atendida = 1 WHERE telefono = ?", (telefono,))


def derivaciones_abiertas(slug: str) -> list[dict[str, Any]]:
    con = conexion(slug)
    with _lock:
        filas = con.execute("SELECT * FROM derivaciones WHERE atendida = 0 ORDER BY id").fetchall()
    return [dict(f) for f in filas]


# --- deduplicación ---------------------------------------------------------------


def registrar_mensaje_visto(slug: str, id_mensaje: str) -> bool:
    """True si es nuevo; False si ya se procesó (reintento de Meta)."""
    con = conexion(slug)
    with _lock:
        try:
            con.execute(
                "INSERT INTO mensajes_vistos (id, visto_en) VALUES (?, ?)",
                (id_mensaje, _ahora_iso()),
            )
        except sqlite3.IntegrityError:
            return False
        # Que la tabla no crezca sin fin: Meta reintenta en horas, no en meses.
        con.execute(
            """DELETE FROM mensajes_vistos WHERE id IN (
                   SELECT id FROM mensajes_vistos ORDER BY visto_en DESC LIMIT -1 OFFSET 5000)"""
        )
    return True
