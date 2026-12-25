"""Un reemplazo del modelo de IA hecho con reglas fijas, para probar sin clave ni costo.

NO es inteligencia artificial: reconoce palabras. Sirve para ver funcionar todo lo
demás, que sí es lo real: el webhook, las seis herramientas, la agenda, los botones y
la derivación a una persona. Se activa con LLM_PROVEEDOR=demo.

Tiene la misma forma que el cliente de OpenAI (`chat.completions.create`), así que el
resto del código no sabe con quién habla. No guarda estado: en cada llamada relee el
historial y deduce en qué iba la conversación. Lo que no entiende, lo deriva.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from . import config, negocio as mod_negocio
from .agenda import formato_amigable
from .negocio import DIAS_ES, Negocio, normalizar

PREGUNTA_NOMBRE = "¿A nombre de quién la registro?"
PREGUNTA_CANCELAR = "¿Confirma que quiere cancelarla?"

FRANJAS = {"manana": ("00:00", "12:00"), "tarde": ("12:00", "18:00"), "noche": ("18:00", "24:00")}
ORDINALES = {"primer": 0, "segund": 1, "tercer": 2, "ultim": -1}

# Palabras que no dicen de qué trata una pregunta.
COMUNES = set(
    "a al algo atienden aceptan bien buenas buenos cada con costo cuanto cuantos cuesta cuestan "
    "de del dia dias donde el ella en es esta estan este favor gracias hay hola la las le "
    "les lo los me mi necesito noches o para por precio precios previa puedo que quiero quisiera "
    "cual cuales como cuando saber se sesion si son su sus tardes tarifa tarifas tengo tiene tienen todo un una uno vale y "
    "cita debo servicio servicios informacion consulta seria disculpe senor senorita llevar".split()
)


@dataclass
class Estado:
    """Lo que se sabe de la conversación hasta un mensaje dado."""

    neg: Negocio
    flujo: str = ""  # agendar | cambiar | cancelar
    consulta: str = ""  # precio | direccion | horario | faq:<respuesta> | desconocido
    social: str = ""  # hola | gracias
    servicio: str = ""
    fecha: date | None = None
    franja: str = ""
    hora: str = ""
    nombre: str = ""
    cita: dict[str, Any] | None = None
    citas_leidas: bool = False
    confirma_cancelar: bool | None = None
    respuesta_dia: dict[str, Any] | None = None  # lo que devolvió consultar_disponibilidad
    opciones: list[str] = field(default_factory=list)
    esperando: str = ""  # nombre | cancelar
    entendido: bool = False
    pregunta: bool = False

    # --- leer ------------------------------------------------------------------

    def leer_cliente(self, texto: str) -> None:
        t = normalizar(texto)
        self.consulta = self.social = ""
        self.entendido = False
        self.pregunta = "?" in texto
        esperando, self.esperando = self.esperando, ""

        if esperando == "cancelar" and re.search(r"\b(si|confirmo|claro|ok|cancel\w*)\b", t):
            self.confirma_cancelar = self.entendido = True
            return
        if esperando == "cancelar" and re.search(r"\bno\b", t):
            self.confirma_cancelar, self.entendido = False, True
            return

        fecha, franja, hora = self._cuando(t)
        servicios = self._servicios(t)

        if esperando == "nombre" and not (fecha or hora or self.pregunta):
            limpio = re.sub(r"(?i)^\s*(soy|me llamo|mi nombre es|a nombre de)\s+", "", texto)
            self.nombre = " ".join(limpio.strip(" .,!").split()[:4])[:60].title()
            self.entendido = bool(self.nombre)
            return

        if boton := re.search(r"boton reprogramar .* cita (c\d{4})", t):
            self._empezar("cambiar")
            self.cita = {"id_cita": boton.group(1)}
            return
        if re.search(r"\b(cancel|anul)\w*", t):
            self._empezar("cancelar")
            return
        if re.search(r"\b(cambi|reprogram|mover|muev|posterg)\w*", t):
            self._empezar("cambiar")
        elif re.search(r"\b(cuanto dura|cuantos minutos)\b", t) and servicios:
            self.consulta = "precio"
        elif re.search(r"\b(cuanto|precios?|cuestan?|costo|tarifas?)\b", t):
            conocido = servicios or not self._palabras(t)
            self.consulta = "precio" if conocido else "desconocido"
        elif not self.flujo and re.search(
            r"\b(citas?|agend\w*|reserv\w*|espacio|cupo|disponib\w*|turno)\b", t
        ) and not self._faq(t):
            self._empezar("agendar")
        elif not self.flujo and (fecha or (self.servicio and re.match(r"(si|ya|dale|claro|ok)\b", t))):
            self._empezar("agendar")
        elif not self.flujo and servicios and self._solo_nombra(t, servicios):
            self._empezar("agendar")  # "quiero un masaje", "relajante"

        if len(servicios) == 1 and self.flujo != "cambiar":
            if servicios[0] != self.servicio:
                self.respuesta_dia, self.opciones = None, []
            self.servicio = servicios[0]
            self.entendido = self.entendido or bool(self.flujo)
        if fecha:
            self.fecha, self.respuesta_dia, self.opciones, self.hora = fecha, None, [], ""
        if franja and franja != self.franja:
            self.franja, self.opciones, self.hora = franja, [], ""
        if hora:
            self.hora = hora
        for raiz, i in ORDINALES.items():
            if self.opciones and re.search(rf"\b{raiz}\w*", t) and -1 <= i < len(self.opciones):
                self.hora = self.opciones[i]
                self.entendido = True
        if len(self.opciones) == 1 and re.match(r"(si|ya|dale|claro|ok|esta bien)\b", t):
            self.hora, self.entendido = self.opciones[0], True
        if fecha or franja or hora or self.consulta:
            self.entendido = True
        if self.entendido:
            return

        if re.search(r"\b(donde|direccion|ubica\w*|quedan?)\b", t):
            self.consulta = "direccion"
        elif re.search(r"\b(horarios?|atienden|abren|cierran)\b", t) and not self._palabras(t) - {
            "horario", "horarios", "abren", "cierran", "atencion", "domingo", "domingos", "sabado", "sabados",
        }:
            self.consulta = "horario"
        elif respuesta := self._faq(t):
            self.consulta = f"faq:{respuesta}"
        elif re.search(r"\bgracias\b", t) or not re.search(r"[a-z]", t) or re.fullmatch(
            r"(ok|ya|si|no|listo|perfecto|genial|de acuerdo|esta bien)[ .!]*", t
        ):
            self.social = "gracias"
        elif re.match(r"(hola|buen[oa]s)\b", t) and not self._palabras(t):
            self.social = "hola"
        self.entendido = bool(self.consulta or self.social)

    def leer_asistente(self, texto: str) -> None:
        if PREGUNTA_NOMBRE in texto:
            self.esperando = "nombre"
        elif PREGUNTA_CANCELAR in texto:
            self.esperando = "cancelar"

    def leer_resultado(self, herramienta: str, r: dict[str, Any]) -> None:
        if herramienta == "consultar_disponibilidad":
            self.respuesta_dia = r
            self.opciones = self._elegir(r.get("horarios_libres") or [])
        elif herramienta == "mis_citas":
            self.citas_leidas = True
            citas = r.get("citas") or []
            pedida = (self.cita or {}).get("id_cita")
            self.cita = next((c for c in citas if not pedida or c["id_cita"] == pedida), None)
        elif herramienta in ("agendar_cita", "reprogramar_cita") and not r.get("ok"):
            self.hora, self.respuesta_dia = "", None
        elif herramienta in ("agendar_cita", "reprogramar_cita", "cancelar_cita"):
            self._empezar("")

    def _empezar(self, flujo: str) -> None:
        self.flujo = flujo
        self.fecha = self.cita = self.respuesta_dia = self.confirma_cancelar = None
        self.franja = self.hora = ""
        self.opciones, self.citas_leidas, self.entendido = [], False, True

    # --- entender ---------------------------------------------------------------

    def _palabras(self, t: str) -> set[str]:
        return set(re.findall(r"[a-z]{3,}", t)) - COMUNES

    def _servicios(self, t: str) -> list[str]:
        """Servicios que calzan mejor. Más de uno = ambiguo ("un masaje")."""
        dichas = {p.rstrip("s") for p in self._palabras(t)}
        puntos = {
            s["nombre"]: len(dichas & {p.rstrip("s") for p in self._palabras(normalizar(s["nombre"]))})
            for s in self.neg.servicios
        }
        mejor = max(puntos.values(), default=0)
        return [n for n, p in puntos.items() if mejor and p == mejor]

    def _solo_nombra(self, t: str, servicios: list[str]) -> bool:
        """Que no confunda "la terapia me dejó peor" con querer una cita."""
        nombres = {p.rstrip("s") for s in servicios for p in self._palabras(normalizar(s))}
        return {p.rstrip("s") for p in self._palabras(t)} <= nombres

    def _faq(self, t: str) -> str:
        dichas = self._palabras(t)
        for f in self.neg.faq:
            if dichas & self._palabras(normalizar(f["p"])):
                return f["r"]
        return ""

    def _cuando(self, t: str) -> tuple[date | None, str, str]:
        hoy = self.neg.ahora().date()
        franja = ""
        if re.search(r"\b(en|por|de) la manana\b", t):
            franja, t = "manana", re.sub(r"\b(en|por|de) la manana\b", " ", t)
        elif m := re.search(r"\b(tarde|noche)\b", t):
            franja = m.group(1)

        fecha = None
        if "pasado manana" in t:
            fecha = hoy + timedelta(days=2)
        elif re.search(r"\bmanana\b", t):
            fecha = hoy + timedelta(days=1)
        elif re.search(r"\bhoy\b", t):
            fecha = hoy
        elif m := re.search(rf"\b({'|'.join(DIAS_ES)})\b", t):
            fecha = hoy + timedelta(days=(DIAS_ES.index(m.group(1)) - hoy.weekday()) % 7 or 7)
        elif m := re.search(r"\b(\d{1,2})/(\d{1,2})\b", t):
            try:
                fecha = date(hoy.year, int(m.group(2)), int(m.group(1)))
                if fecha < hoy:
                    fecha = fecha.replace(year=hoy.year + 1)
            except ValueError:
                fecha = None

        hora = ""
        m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b", t) or re.search(
            r"\ba las? (\d{1,2})(?::(\d{2}))?()", t
        ) or re.search(r"\b(\d{1,2}):(\d{2})()\b", t)
        if m:
            h, minutos, sufijo = int(m.group(1)), int(m.group(2) or 0), m.group(3)
            if h < 12 and (sufijo == "p" or (not sufijo and h < 8)):
                h += 12  # "a las 4" en un consultorio es de la tarde
            if h < 24 and minutos < 60:
                hora = f"{h:02d}:{minutos:02d}"
        return fecha, franja, hora

    def _elegir(self, libres: list[str]) -> list[str]:
        desde, hasta = FRANJAS.get(self.franja, ("00:00", "24:00"))
        en_franja = [h for h in libres if desde <= h < hasta] or libres
        if len(en_franja) <= 3:
            return en_franja
        return [en_franja[0], en_franja[len(en_franja) // 2], en_franja[-1]]


Accion = tuple[str, dict[str, Any]] | str  # una llamada a herramienta, o el texto final


def _hora(h: str) -> str:
    return formato_amigable(date(2027, 1, 1), h).split(" a las ")[1]


def _dia(f: date) -> str:
    return formato_amigable(f, "00:00").split(" a las ")[0]


def _lista(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else ", ".join(partes[:-1]) + " o " + partes[-1]


def _tras_resultado(e: Estado, herramienta: str, r: dict[str, Any]) -> str | None:
    """Lo que se dice cuando una herramienta cierra el tema. None = seguir el flujo."""
    if herramienta == "derivar_a_humano":
        return "Eso prefiero que se lo confirme el encargado. Ya le avisé: en un momento le escribe por aquí."
    if herramienta == "mis_citas" and not e.cita:
        return "No encuentro citas pendientes con este número. Si desea, le busco un horario nuevo."
    if herramienta == "cancelar_cita" and r.get("ok"):
        politica = f" Le recuerdo: {r['aviso_politica']}" if r.get("aviso_politica") else ""
        return f"Listo, cancelé su cita del {r['cancelada']['cuando']}.{politica} Cuando guste le busco otro día."
    if herramienta == "agendar_cita" and r.get("ok"):
        return (f"Listo, {r['cliente']} 🙌 Su cita de {r['servicio'].lower()} quedó para el "
                f"{r['cuando']}. Lo esperamos en {r['direccion']}.")
    if herramienta == "reprogramar_cita" and r.get("ok"):
        return f"Listo, moví su cita: ahora es el {r['cuando']}. Lo esperamos en {r['direccion']}."
    if r.get("ok") is False and r.get("otros_horarios_ese_dia"):
        return f"Ese horario ya no está libre. Me quedan: {_lista([_hora(h) for h in r['otros_horarios_ese_dia'][:3]])}. ¿Cuál prefiere?"
    return None


def _derivar(motivo: str, texto: str) -> Accion:
    return "derivar_a_humano", {"motivo": motivo, "resumen": f'Preguntó: "{texto[:200]}"'}


def _consulta(e: Estado, texto: str) -> Accion:
    neg = e.neg
    if e.consulta == "precio":
        nombres = e._servicios(normalizar(texto)) or [s["nombre"] for s in neg.servicios]
        lineas = [f"{n}: S/ {neg.servicio(n)['precio_soles']} ({neg.duracion_de(n)} min)" for n in nombres]
        return "\n".join(lineas) + "\n¿Le busco un horario?"
    if e.consulta == "direccion":
        return f"Estamos en {neg.direccion}."
    if e.consulta == "horario":
        return f"Atendemos {neg.horarios}. ¿Le busco un horario?"
    if e.consulta.startswith("faq:"):
        return e.consulta[4:]
    return _derivar("fuera_de_guion", texto)


def _horario(e: Estado, servicio: str) -> Accion | None:
    """Consulta el día y ofrece horas, hasta que el cliente elija una libre."""
    if e.fecha is None:
        return "¿Para qué día le busco horario?"
    if e.respuesta_dia is None:
        return "consultar_disponibilidad", {"fecha": e.fecha.isoformat(), "servicio": servicio}
    libres = e.respuesta_dia.get("horarios_libres") or []
    if e.hora in libres:
        return None
    if not libres:
        motivo = e.respuesta_dia.get("motivo_cerrado")
        if motivo:
            razon = f"El {_dia(e.fecha)} no atendemos ({motivo})."
        elif not e.respuesta_dia.get("el_negocio_atiende_ese_dia", True):
            razon = f"El {_dia(e.fecha)} no atendemos."
        else:
            razon = f"El {_dia(e.fecha)} ya no me queda espacio."
        otros = [_dia(date.fromisoformat(d["fecha"])) for d in e.respuesta_dia.get("dias_alternativos", [])]
        return f"{razon} Tengo espacio el {_lista(otros)}. ¿Cuál le acomoda?" if otros else f"{razon} ¿Probamos otro día?"
    if not e.opciones:
        e.opciones = e._elegir(libres)
    inicio = f"A las {_hora(e.hora)} no tengo libre." if e.hora else ""
    desde, hasta = FRANJAS.get(e.franja, ("00:00", "24:00"))
    if not inicio and not any(desde <= h < hasta for h in e.opciones):
        inicio = "En esa parte del día no me queda espacio."
    horas = _lista([_hora(h) for h in e.opciones])
    return f"{inicio} El {_dia(e.fecha)} tengo {horas}. ¿Cuál prefiere?".strip()


def decidir(e: Estado, texto: str) -> Accion:
    if e.consulta:
        return _consulta(e, texto)
    if not e.entendido and (e.pregunta or not e.flujo):
        return _derivar("fuera_de_guion", texto)

    if e.flujo in ("cambiar", "cancelar") and not e.citas_leidas:
        return "mis_citas", {}

    if e.flujo == "agendar":
        if not e.servicio:
            nombres = e._servicios(normalizar(texto)) or [s["nombre"] for s in e.neg.servicios]
            return f"Con gusto. ¿Qué servicio desea: {_lista([n.lower() for n in nombres])}?"
        falta = _horario(e, e.servicio)
        if falta:
            return falta
        if not e.nombre:
            return f"Perfecto, {formato_amigable(e.fecha, e.hora)}. {PREGUNTA_NOMBRE}"
        return "agendar_cita", {"fecha": e.fecha.isoformat(), "hora": e.hora,
                                "nombre_cliente": e.nombre, "servicio": e.servicio}
    if e.flujo == "cambiar" and e.cita:
        if e.fecha is None:
            return f"Su cita es el {e.cita['cuando']}. ¿Para qué día la cambiamos?"
        return _horario(e, e.cita["servicio"]) or (
            "reprogramar_cita",
            {"id_cita": e.cita["id_cita"], "nueva_fecha": e.fecha.isoformat(), "nueva_hora": e.hora},
        )
    if e.flujo == "cancelar" and e.cita:
        if e.confirma_cancelar is None:
            return f"Su cita es el {e.cita['cuando']}. {PREGUNTA_CANCELAR}"
        if e.confirma_cancelar:
            return "cancelar_cita", {"id_cita": e.cita["id_cita"]}
        return "De acuerdo, su cita sigue en pie."

    if e.social == "gracias":
        return "A usted. Que tenga buen día 🙂"
    return e.neg.mensaje_bienvenida or "¡Hola! ¿En qué le ayudo?"


def siguiente(neg: Negocio, mensajes: list[dict[str, Any]]) -> Accion:
    """Relee la conversación completa y decide el próximo paso."""
    e = Estado(neg)
    texto = ""
    for m in mensajes:
        if m["role"] == "user":
            texto = m["content"]
            e.leer_cliente(texto)
        elif m["role"] == "assistant":
            e.leer_asistente(m.get("content") or "")
        elif m["role"] == "tool":
            e.leer_resultado(m["name"], json.loads(m["content"]))

    ultimo = mensajes[-1]
    if ultimo["role"] == "tool":
        cierre = _tras_resultado(e, ultimo["name"], json.loads(ultimo["content"]))
        if cierre:
            return cierre
        # La duda del cliente ya se atendió con la herramienta; sigue el flujo.
        e.consulta, e.entendido = "", True
    return decidir(e, texto)


class ModeloDemo:
    """Con la forma justa del cliente de OpenAI: `.chat.completions.create(...)`."""

    def __init__(self) -> None:
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._crear))

    def _crear(self, messages: list[dict[str, Any]], **_: Any) -> Any:
        neg = mod_negocio.cargar(config.NEGOCIO_SLUG)
        accion = siguiente(neg, [m for m in messages if m["role"] != "system"])
        if isinstance(accion, str):
            mensaje = SimpleNamespace(content=accion, tool_calls=None)
        else:
            nombre, args = accion
            funcion = SimpleNamespace(name=nombre, arguments=json.dumps(args, ensure_ascii=False))
            mensaje = SimpleNamespace(
                content=None, tool_calls=[SimpleNamespace(id=f"demo_{len(messages)}", function=funcion)]
            )
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje)])
