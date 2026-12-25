"""La consola de Windows viene en cp1252 y revienta con tildes/emojis del negocio.

Cualquier script que imprima respuestas del agente llama a preparar() primero.
"""

import sys


def preparar() -> None:
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass  # no es una consola normal (pipe, notebook): no hay nada que arreglar
