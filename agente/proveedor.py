"""El proveedor de IA: un solo cliente para todos, vía la API estilo OpenAI.

Gemini, OpenAI, DeepSeek, Groq y OpenRouter hablan el mismo protocolo (Chat
Completions). Por eso usamos el SDK de `openai` con `base_url` configurable: cambiar
de proveedor es cambiar dos líneas del .env, no reescribir el agente. Si mañana uno
sube de precio o saca un modelo mejor, nos movemos el mismo día.

Por defecto: Gemini 3.1 Flash-Lite — barato, rápido (importa: el cliente espera en
WhatsApp) y con buen manejo de herramientas.
"""

import logging
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI

from . import config

log = logging.getLogger("agente.proveedor")


@dataclass(frozen=True)
class Perfil:
    """Lo que cambia entre proveedores. Todo lo demás del código es idéntico."""

    base_url: str | None
    modelo: str
    env_key: str
    # Los modelos nuevos de OpenAI rechazan max_tokens y piden max_completion_tokens.
    param_tope_salida: str = "max_tokens"
    # Los modelos de razonamiento de OpenAI rechazan temperature.
    acepta_temperatura: bool = True
    # GPT-5 en Chat Completions no admite razonamiento y herramientas a la vez.
    extra: dict[str, Any] = field(default_factory=dict)


PERFILES: dict[str, Perfil] = {
    "gemini": Perfil(
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        modelo="gemini-3.1-flash-lite",
        env_key="GEMINI_API_KEY",
    ),
    "openai": Perfil(
        base_url=None,  # el SDK usa el suyo
        modelo="gpt-5-mini",
        env_key="OPENAI_API_KEY",
        param_tope_salida="max_completion_tokens",
        acepta_temperatura=False,
        extra={"reasoning_effort": "none"},
    ),
    "deepseek": Perfil(  # servidores en China: no mandar datos sensibles
        base_url="https://api.deepseek.com/v1",
        modelo="deepseek-v4-flash",
        env_key="DEEPSEEK_API_KEY",
    ),
    "groq": Perfil(  # modelos abiertos
        base_url="https://api.groq.com/openai/v1",
        modelo="openai/gpt-oss-20b",
        env_key="GROQ_API_KEY",
    ),
    "openrouter": Perfil(  # un solo pago, cualquier modelo; útil para comparar
        base_url="https://openrouter.ai/api/v1",
        modelo="google/gemini-3.1-flash-lite",
        env_key="OPENROUTER_API_KEY",
    ),
    # Sin IA: reglas fijas que imitan la forma del cliente, para probar sin clave.
    "demo": Perfil(base_url=None, modelo="reglas-fijas", env_key=""),
}

_cliente: Any = None


def perfil() -> Perfil:
    nombre = config.LLM_PROVEEDOR
    if nombre not in PERFILES:
        raise ValueError(
            f"LLM_PROVEEDOR='{nombre}' no existe. Opciones: {', '.join(PERFILES)}"
        )
    base = PERFILES[nombre]
    # El .env puede pisar el modelo y la URL sin tocar código.
    return Perfil(
        base_url=config.LLM_BASE_URL or base.base_url,
        modelo=config.LLM_MODELO or base.modelo,
        env_key=base.env_key,
        param_tope_salida=base.param_tope_salida,
        acepta_temperatura=base.acepta_temperatura,
        extra=base.extra,
    )


def cliente() -> Any:
    global _cliente
    if _cliente is None:
        p = perfil()
        if config.LLM_PROVEEDOR == "demo":
            from .modelo_demo import ModeloDemo

            _cliente = ModeloDemo()
            return _cliente
        clave = config.llave_del_llm()
        if not clave:
            raise RuntimeError(
                f"Falta la API key del proveedor '{config.LLM_PROVEEDOR}': "
                f"define {p.env_key} (o LLM_API_KEY) en el .env"
            )
        _cliente = OpenAI(api_key=clave, base_url=p.base_url, timeout=30.0, max_retries=2)
        log.info("IA: %s · modelo %s", config.LLM_PROVEEDOR, p.modelo)
    return _cliente


def usar_cliente(falso: Any) -> None:
    """Para pruebas: inyecta un doble con la misma forma que el cliente de OpenAI."""
    global _cliente
    _cliente = falso


def responder(
    system: str,
    mensajes: list[dict[str, Any]],
    herramientas: list[dict[str, Any]],
    max_salida: int,
    temperatura: float = 0.3,
) -> Any:
    """Una llamada al modelo. Devuelve el `message` del proveedor tal cual."""
    p = perfil()
    argumentos: dict[str, Any] = {
        "model": p.modelo,
        # El system va como primer mensaje: así lo espera esta API (y así se cachea
        # solo, porque el prefijo no cambia entre llamadas).
        "messages": [{"role": "system", "content": system}] + mensajes,
        "tools": herramientas,
        "tool_choice": "auto",
        p.param_tope_salida: max_salida,
        **p.extra,
    }
    if p.acepta_temperatura:
        argumentos["temperature"] = temperatura

    respuesta = cliente().chat.completions.create(**argumentos)
    return respuesta.choices[0].message


def a_dict(mensaje: Any) -> dict[str, Any]:
    """El mensaje del asistente como dict plano, para guardarlo en SQLite."""
    salida: dict[str, Any] = {"role": "assistant", "content": mensaje.content or ""}
    llamadas = getattr(mensaje, "tool_calls", None)
    if llamadas:
        salida["tool_calls"] = [_llamada_a_dict(t) for t in llamadas]
    return salida


def _llamada_a_dict(llamada: Any) -> dict[str, Any]:
    salida: dict[str, Any] = {
        "id": llamada.id,
        "type": "function",
        "function": {"name": llamada.function.name, "arguments": llamada.function.arguments},
    }
    # Gemini manda una "firma de pensamiento" con cada llamada y exige que se la
    # devolvamos tal cual en el historial; sin ella responde 400 y la conversación se
    # cae justo al consultar horarios. Los demás proveedores no mandan extra_content.
    extra = getattr(llamada, "extra_content", None)
    if extra:
        salida["extra_content"] = extra if isinstance(extra, dict) else extra.model_dump()
    return salida
