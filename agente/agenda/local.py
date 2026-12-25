"""Backend local: los ocupados son las citas confirmadas en SQLite.

Es el modo demo. No hay calendario externo, así que crear/mover/borrar evento no
hacen nada: la fila de la cita en `almacen` ya es la verdad.
"""

from datetime import datetime, timedelta

from .. import almacen
from ..negocio import Negocio, Profesional
from .motor import Intervalo, inicio_de


class BackendLocal:
    def __init__(self, neg: Negocio):
        self.neg = neg

    def ocupados(
        self, prof: Profesional, inicio: datetime, fin: datetime, excluir_cita: dict | None
    ) -> list[Intervalo]:
        excluir_id = (excluir_cita or {}).get("id")
        intervalos: list[Intervalo] = []
        for c in almacen.citas_en_fecha(self.neg.slug, inicio.date().isoformat(), prof.id):
            if c["id"] == excluir_id:
                continue
            ini = inicio_de(self.neg, c)
            intervalos.append((ini, ini + timedelta(minutes=int(c["duracion_min"]))))
        return intervalos

    def crear_evento(self, prof: Profesional, cita: dict, inicio: datetime, fin: datetime) -> str | None:
        return None

    def mover_evento(self, prof: Profesional, event_id: str, inicio: datetime, fin: datetime) -> None:
        return None

    def borrar_evento(self, prof: Profesional, event_id: str) -> None:
        return None
