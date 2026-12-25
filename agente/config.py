"""Configuración del proceso: variables de entorno + qué negocio atiende esta instancia.

Un proceso = un negocio. Se elige con la variable NEGOCIO (slug de negocios/<slug>.json).
"""

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent.parent

# El .env se carga una sola vez al importar; override=False para que una variable
# ya exportada en la terminal gane sobre el archivo (útil al probar varios negocios).
load_dotenv(RAIZ / ".env", override=False)

NEGOCIO_SLUG = os.getenv("NEGOCIO", "fisio-nube-azul")

# --- IA ---------------------------------------------------------------------------
# Todos los proveedores hablan la API estilo OpenAI, así que cambiar de uno a otro es
# cambiar estas variables. "demo" no usa IA: ver modelo_demo.py.
LLM_PROVEEDOR = os.getenv("LLM_PROVEEDOR", "gemini").lower()
LLM_MODELO = os.getenv("LLM_MODELO", "")  # vacío = el default del proveedor
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "")  # vacío = el default del proveedor

# Meta retira versiones viejas de su API: revisar el changelog de vez en cuando.
GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v26.0")

WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WEBHOOK_VERIFY_TOKEN = os.getenv("WEBHOOK_VERIFY_TOKEN", "")
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")

# Dónde vive la verdad de la agenda:
#   local  -> SQLite propio (demo, o negocio sin Google)
#   google -> Google Calendar del negocio (producción). Necesita la service account
#             y que el dueño comparta su calendario con ese correo.
AGENDA_BACKEND = os.getenv("AGENDA_BACKEND", "local").lower()
GOOGLE_SERVICE_ACCOUNT_JSON = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "")

DIR_NEGOCIOS = RAIZ / "negocios"
DIR_DATOS = RAIZ / "datos"

# Un chat derivado a humano queda mudo este rato para que el bot no pise al dueño
# mientras atiende.
MINUTOS_SILENCIO_TRAS_HANDOFF = 120

# La ventana de 24 h de Meta, con un margen para no arriesgar el error 131047.
MINUTOS_VENTANA_24H = 24 * 60 - 5


def llave_del_llm() -> str:
    """La API key del proveedor activo: su variable propia, o LLM_API_KEY genérica."""
    from .proveedor import PERFILES

    propia = PERFILES[LLM_PROVEEDOR].env_key if LLM_PROVEEDOR in PERFILES else ""
    return os.getenv(propia, "") or os.getenv("LLM_API_KEY", "")


def faltantes_para_whatsapp() -> list[str]:
    """Variables sin las que no se puede atender un WhatsApp de verdad."""
    requeridas = {
        "WHATSAPP_TOKEN": WHATSAPP_TOKEN,
        "WHATSAPP_PHONE_NUMBER_ID": WHATSAPP_PHONE_NUMBER_ID,
        "WEBHOOK_VERIFY_TOKEN": WEBHOOK_VERIFY_TOKEN,
        "WHATSAPP_APP_SECRET": WHATSAPP_APP_SECRET,
    }
    faltan = [nombre for nombre, valor in requeridas.items() if not valor]
    if LLM_PROVEEDOR != "demo" and not llave_del_llm():
        from .proveedor import PERFILES

        propia = PERFILES.get(LLM_PROVEEDOR)
        faltan.append(propia.env_key if propia else "LLM_API_KEY")
    if AGENDA_BACKEND == "google" and not GOOGLE_SERVICE_ACCOUNT_JSON:
        faltan.append("GOOGLE_SERVICE_ACCOUNT_JSON")
    return faltan
