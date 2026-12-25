"""La agenda del negocio: huecos libres, agendar, cancelar, reprogramar.

El cálculo de huecos es nuestro (Google Calendar no lo hace: solo devuelve ocupados).
Dónde viven los ocupados lo decide el backend:
- `local`  -> SQLite propio (demo).
- `google` -> Google Calendar del negocio, que es la verdad cuando hay cliente real:
              si el dueño agenda a mano, el bot lo ve.
"""

from .motor import (  # noqa: F401
    Hueco,
    agendar,
    cancelar,
    citas_de,
    confirmar_por_cliente,
    formato_amigable,
    huecos_libres,
    inicio_de,
    reprogramar,
    resumen_huecos,
    usar_backend,
)
