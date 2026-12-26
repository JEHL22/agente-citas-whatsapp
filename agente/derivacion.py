"""Cuándo pasa la conversación a una persona, y por qué motivo.

Hay dos caminos, a propósito:
- Reglas fijas (este archivo), que corren ANTES del modelo: pedir una persona, y las
  frases de `derivar_siempre` del JSON del negocio (urgencias, temas médicos). Son los
  casos donde equivocarse sale caro, así que no dependen de que el modelo acierte.
- El modelo, con la herramienta `derivar_a_humano`: reclamos y preguntas que no están
  en los datos del negocio. Eso necesita entender el mensaje, no buscar palabras.

Si el modelo falla (sin red, sin respuesta, conversación trabada) también se deriva:
un cliente nunca se queda esperando a un bot caído.
"""

import re
from dataclasses import dataclass

from .negocio import Negocio, normalizar

# Código que se guarda -> por qué se deriva (lo lee la persona que atiende).
MOTIVOS = {
    "pide_persona": "El cliente pidió hablar con una persona",
    "urgencia": "Mencionó una señal de alarma de salud",
    "tema_medico": "Pregunta clínica: la responde un profesional",
    "reclamo": "Hay una queja o molestia",
    "fuera_de_guion": "Preguntó algo que no está en los datos del negocio",
    "falla_tecnica": "El agente no pudo responder",
    "otro": "Otro motivo",
}

_PERSONA = r"(persona|humano|alguien|encargad[oa]|duen[oa]|asesor[a]?|recepcionista|fisioterapeuta|doctor[a]?)"
_PIDE_PERSONA = re.compile(
    rf"\b(hablar|hable|conversar|comunicar\w*|contactar\w*|pasar|paseme|paselo|pasame)\b.{{0,30}}\b{_PERSONA}\b"
    rf"|\bque me (atienda|llame|escriba|responda)\b.{{0,15}}\b{_PERSONA}\b"
    r"|\b(persona real|atencion humana|no quiero (hablar con )?un (bot|robot))\b"
)

RESPUESTA_PIDE_PERSONA = (
    "Claro, ya le avisé al encargado. En un momento le escribe una persona por este mismo chat."
)


@dataclass(frozen=True)
class Regla:
    motivo: str
    respuesta: str


def _aparece(frase: str, texto: str) -> bool:
    """¿Está la frase en el texto? « ... » admite hasta 25 letras de por medio: así
    "duele ... pecho" cubre "me duele mucho el pecho" sin escribir cada variante."""
    partes = [re.escape(p) for p in normalizar(frase).split(" ... ")]
    return re.search(r"\b" + r"\b.{0,25}?\b".join(partes) + r"\b", texto) is not None


def por_regla(neg: Negocio, texto: str) -> Regla | None:
    """La regla fija que aplica a este mensaje, o None si lo atiende el modelo."""
    t = normalizar(texto)
    # Primero las del negocio: si alguien dice "no puedo respirar, quiero hablar con
    # alguien", la respuesta que importa es la de la urgencia.
    for regla in neg.derivar_siempre:
        if any(_aparece(f, t) for f in regla["frases"]):
            return Regla(regla["motivo"], regla["respuesta"])
    if _PIDE_PERSONA.search(t):
        return Regla("pide_persona", RESPUESTA_PIDE_PERSONA)
    return None
