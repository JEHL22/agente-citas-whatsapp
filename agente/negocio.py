"""El negocio: se carga de negocios/<slug>.json y se convierte en el system prompt.

El bot solo sabe lo que está en ese archivo. Por eso el prompt
se arma exclusivamente desde el JSON — no hay datos del negocio escritos en el código.
"""

import json
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import config

DIAS_ES = ["lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo"]
DIAS_BONITOS = {
    "lunes": "lunes", "martes": "martes", "miercoles": "miércoles",
    "jueves": "jueves", "viernes": "viernes", "sabado": "sábado", "domingo": "domingo",
}


@dataclass
class Profesional:
    """Quien atiende: un terapeuta, una sala, un sillón. Cada uno con su calendario.

    Si el negocio no declara `profesionales`, se crea uno implícito con los datos
    del negocio y el bot nunca pregunta "¿con quién?".
    """

    id: str
    nombre: str
    calendar_id: str = ""
    servicios: list[str] | None = None  # None = atiende todos
    horario_semanal: dict[str, list[str]] | None = None  # None = el del negocio
    fechas_bloqueadas: list[Any] = field(default_factory=list)
    elegible_por_cliente: bool = True  # False: el cliente no elige (salas iguales)

    def atiende(self, servicio: str) -> bool:
        if self.servicios is None:
            return True
        return normalizar(servicio) in {normalizar(s) for s in self.servicios}


@dataclass
class Negocio:
    slug: str
    nombre: str
    rubro: str
    direccion: str
    horarios: str
    horario_semanal: dict[str, list[str]]
    servicios: list[dict[str, Any]]
    faq: list[dict[str, str]]
    duracion_cita_min: int
    tono: str
    telefono_dueno_handoff: str
    ciudad: str = ""
    reglas_extra: str = ""
    mensaje_bienvenida: str = ""
    zona_horaria: str = "America/Lima"
    buffer_min: int = 0
    intervalo_huecos_min: int | None = None  # cada cuánto se ofrece un inicio
    anticipacion_min: int = 30  # nadie reserva para dentro de 5 minutos
    fechas_bloqueadas: list[Any] = field(default_factory=list)
    calendar_id: str = ""  # Google Calendar del negocio (si hay un solo profesional)
    profesionales: list[dict[str, Any]] = field(default_factory=list)
    politica_cancelacion: dict[str, Any] = field(default_factory=dict)
    derivar_siempre: list[dict[str, Any]] = field(default_factory=list)  # ver derivacion.py
    _crudo: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.zona_horaria)

    def ahora(self) -> datetime:
        return datetime.now(self.tz)

    def nombre_corto(self) -> str:
        """'Fisio Nube Azul | Terapia física' -> 'Fisio Nube Azul' (para hablar natural)."""
        return self.nombre.split("|")[0].strip()

    # --- servicios -------------------------------------------------------------

    def servicio(self, nombre: str) -> dict[str, Any] | None:
        """Busca un servicio por nombre, tolerando mayúsculas, tildes y recortes."""
        if not nombre:
            return None
        buscado = normalizar(nombre)
        for s in self.servicios:
            if normalizar(s["nombre"]) == buscado:
                return s
        for s in self.servicios:
            n = normalizar(s["nombre"])
            if buscado in n or n in buscado:
                return s
        return None

    def duracion_de(self, servicio: str | None) -> int:
        s = self.servicio(servicio) if servicio else None
        return int((s or {}).get("duracion_min") or self.duracion_cita_min)

    # --- profesionales ---------------------------------------------------------

    def lista_profesionales(self) -> list[Profesional]:
        if not self.profesionales:
            return [
                Profesional(
                    id="principal",
                    nombre=self.nombre_corto(),
                    calendar_id=self.calendar_id,
                    elegible_por_cliente=False,
                )
            ]
        conocidos = set(Profesional.__dataclass_fields__)
        return [
            Profesional(**{k: v for k, v in p.items() if k in conocidos})
            for p in self.profesionales
        ]

    def profesional(self, id_o_nombre: str | None) -> Profesional | None:
        if not id_o_nombre:
            return None
        buscado = normalizar(id_o_nombre)
        for p in self.lista_profesionales():
            if normalizar(p.id) == buscado or normalizar(p.nombre) == buscado:
                return p
        for p in self.lista_profesionales():
            if buscado in normalizar(p.nombre):
                return p
        return None

    def cliente_elige_profesional(self) -> bool:
        return sum(1 for p in self.lista_profesionales() if p.elegible_por_cliente) > 1

    def horario_de(self, prof: Profesional, fecha: date) -> list[str] | None:
        semanal = prof.horario_semanal or self.horario_semanal
        return semanal.get(DIAS_ES[fecha.weekday()])

    def esta_bloqueado(self, prof: Profesional, fecha: date) -> str | None:
        """Devuelve el motivo si ese día no se atiende (feriado, vacaciones)."""
        for bloque in list(self.fechas_bloqueadas) + list(prof.fechas_bloqueadas):
            motivo = _bloqueo_aplica(bloque, fecha)
            if motivo is not None:
                return motivo
        return None


def _bloqueo_aplica(bloque: Any, fecha: date) -> str | None:
    """Un bloqueo es una fecha suelta o {"desde": ..., "hasta": ..., "motivo": ...}.

    Las fechas van como "2027-03-15" (una sola vez) o "12-25" (todos los años).
    """
    if isinstance(bloque, str):
        bloque = {"desde": bloque}
    desde = _fecha_bloqueo(bloque["desde"], fecha.year)
    hasta = _fecha_bloqueo(bloque.get("hasta", bloque["desde"]), fecha.year)
    if desde <= fecha <= hasta:
        return bloque.get("motivo") or "no se atiende ese día"
    return None


def _fecha_bloqueo(texto: str, anio: int) -> date:
    return date.fromisoformat(f"{anio}-{texto}" if len(texto) == 5 else texto)


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes ni signos de apertura: para comparar lo que escribe la gente."""
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.lower().split())


def cargar(slug: str | None = None) -> Negocio:
    slug = slug or config.NEGOCIO_SLUG
    ruta: Path = config.DIR_NEGOCIOS / f"{slug}.json"
    if not ruta.exists():
        raise FileNotFoundError(
            f"No existe {ruta}. Cada negocio necesita su archivo de config "
            f"(copiar negocios/fisio-nube-azul.json)."
        )
    datos = json.loads(ruta.read_text(encoding="utf-8"))

    faltan = [c for c in ("slug", "nombre", "horario_semanal", "servicios") if c not in datos]
    if faltan:
        raise ValueError(f"{ruta.name} sin campos obligatorios: {', '.join(faltan)}")

    conocidos = {f for f in Negocio.__dataclass_fields__ if not f.startswith("_")}
    neg = Negocio(**{k: v for k, v in datos.items() if k in conocidos}, _crudo=datos)

    ids = [p.id for p in neg.lista_profesionales()]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{ruta.name}: hay profesionales con el mismo id")
    return neg


# --- system prompt ---------------------------------------------------------------


def _lista_servicios(neg: Negocio) -> str:
    lineas = []
    for s in neg.servicios:
        precio = s.get("precio_soles")
        precio_txt = f"S/ {precio}" if precio is not None else "precio no registrado"
        lineas.append(f"- {s['nombre']}: {precio_txt} · {neg.duracion_de(s['nombre'])} min")
    return "\n".join(lineas)


def _lista_faq(neg: Negocio) -> str:
    if not neg.faq:
        return "(sin preguntas frecuentes registradas)"
    return "\n".join(f"- P: {f['p']}\n  R: {f['r']}" for f in neg.faq)


def _bloque_profesionales(neg: Negocio) -> str:
    profs = [p for p in neg.lista_profesionales() if p.elegible_por_cliente]
    if len(profs) < 2:
        return ""
    lineas = []
    for p in profs:
        atiende = "todos los servicios" if p.servicios is None else ", ".join(p.servicios)
        lineas.append(f"- {p.nombre} (id: {p.id}): {atiende}")
    return (
        "\nQuiénes atienden:\n" + "\n".join(lineas) +
        "\nAl agendar pregunta una sola vez si prefiere a alguien en particular o "
        "\"el primero disponible\". Si no le importa, no insistas.\n"
    )


def _bloque_cancelacion(neg: Negocio) -> str:
    texto = (neg.politica_cancelacion or {}).get("texto", "").strip()
    return f"\nPolítica de cancelación: {texto}\n" if texto else ""


def system_prompt(neg: Negocio) -> str:
    """El prompt del negocio.

    La fecha y hora van al FINAL a propósito: es lo único que cambia entre llamadas,
    así todo lo de arriba (datos, reglas, tono) es un prefijo estable y el proveedor
    lo cachea solo, que es la mitad del costo por conversación.
    """
    ahora = neg.ahora()
    dia_hoy = DIAS_BONITOS[DIAS_ES[ahora.weekday()]]

    saludo = (
        f'\nSaludo: SOLO si todavía no le has escrito nada a este cliente en este chat, '
        f'arranca con algo así: "{neg.mensaje_bienvenida}" (adáptalo si ya te preguntó '
        f"algo concreto: en ese caso saluda corto y responde de una). Si ya hay "
        f"mensajes tuyos más arriba, NO vuelvas a saludar: responde directo.\n"
        if neg.mensaje_bienvenida
        else ""
    )

    lugar = f" en {neg.ciudad}" if neg.ciudad else ""
    return f"""Eres el asistente virtual que contesta el WhatsApp de {neg.nombre_corto()}, un \
negocio de {neg.rubro}{lugar}. Le escribes a clientes reales desde el número del negocio: \
hablas natural y amable, como en recepción.

## Datos del negocio (lo ÚNICO que sabes)
Nombre: {neg.nombre}
Dirección: {neg.direccion}
Horarios de atención: {neg.horarios}

Servicios, precios y duración:
{_lista_servicios(neg)}
{_bloque_profesionales(neg)}
Preguntas frecuentes ya respondidas por el negocio:
{_lista_faq(neg)}
{_bloque_cancelacion(neg)}
## Reglas que no puedes romper
1. Solo respondes con la información de arriba. Si te preguntan algo que no está \
(otro servicio, un precio que no figura, si aceptan un seguro, si atiende tal doctor), \
NO lo inventes ni lo supongas: dilo con naturalidad y usa la herramienta \
derivar_a_humano para que el encargado responda.
2. Para hablar de horarios libres usa SIEMPRE consultar_disponibilidad. Jamás afirmes \
que hay o no hay espacio por tu cuenta.
3. Solo das una cita por confirmada después de que agendar_cita (o reprogramar_cita) \
responda que quedó registrada. Antes de eso di "le confirmo en un momento", nunca "ya quedó".
4. Para cambiar o cancelar una cita: PRIMERO llama a mis_citas para encontrar la cita \
original y su id; DESPUÉS consulta el nuevo horario y usa reprogramar_cita con ese id. \
Nunca agendes una cita nueva dejando la anterior en pie.
5. Si la persona pide hablar con alguien, se queja, reclama o el tema se sale de \
consultas y citas, usa derivar_a_humano de inmediato.
6. {neg.reglas_extra}

## Cómo escribes
Tono: {neg.tono}.
Es WhatsApp: mensajes cortos, sin listas con viñetas largas, sin negritas markdown, \
sin párrafos de más de 3 líneas. Una sola pregunta por mensaje.
No hables de sistemas, herramientas, ids ni "la base de datos". Si te preguntan si eres \
una persona o un robot, di la verdad: eres el asistente virtual del negocio, y si prefiere \
puede atenderlo una persona.
Los precios en soles, así: S/ 60.
No mandes varios mensajes donde va uno: cada mensaje que sale cuesta.
{saludo}
## Para agendar necesitas
- Qué servicio quiere (si no lo dice, propónle los que hay).
- Día y hora (ofrécele 2 o 3 opciones concretas con consultar_disponibilidad).
- Su nombre (pídelo una sola vez, al final, antes de agendar).
Con eso llamas a agendar_cita y recién ahí confirmas con día, hora y dirección.

## Fecha y hora
Ahora mismo es {dia_hoy} {ahora.strftime('%d/%m/%Y, %I:%M %p').lower()} (hora local, {neg.zona_horaria}).
Usa esto para entender "mañana", "el sábado", "más tarde". Nunca inventes la fecha."""
