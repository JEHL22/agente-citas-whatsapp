"""Abre el simulador en http://127.0.0.1:8000 — no necesita claves.

    python -m simulador          # reglas fijas en vez de IA: gratis y sin clave
    python -m simulador --ia     # con el proveedor de IA del .env (gasta tokens)

Nunca manda nada a Meta y usa una base temporal que se borra al cerrar.
"""

import argparse
import os
import secrets
import tempfile


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m simulador")
    ap.add_argument("--ia", action="store_true", help="usa el proveedor de IA del .env")
    ap.add_argument("--puerto", type=int, default=8000)
    args = ap.parse_args()

    # Antes de importar el agente: config lee el entorno una sola vez.
    if not args.ia:
        os.environ["LLM_PROVEEDOR"] = "demo"
    os.environ["AGENDA_BACKEND"] = "local"
    os.environ["WHATSAPP_APP_SECRET"] = secrets.token_hex(16)

    import uvicorn

    from agente import almacen

    from . import app as simulador

    with tempfile.TemporaryDirectory(prefix="agente-simulador-") as carpeta:
        simulador.preparar(carpeta)
        print(f"\n  Simulador listo: http://127.0.0.1:{args.puerto}   (Ctrl+C para cerrar)\n")
        try:
            uvicorn.run(simulador.app, host="127.0.0.1", port=args.puerto, log_level="warning")
        finally:
            almacen.cerrar_todo()  # Windows no borra un archivo abierto


if __name__ == "__main__":
    main()
