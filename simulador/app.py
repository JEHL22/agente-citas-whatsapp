"""El servidor del simulador.

Cada mensaje escrito en la página se convierte en el mismo JSON que manda Meta, se
firma, y entra por `POST /webhook` del servidor real. Lo único reemplazado es la
salida: en vez de ir a graph.facebook.com, los mensajes caen en un buzón en memoria.
"""

import json
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import recordatorios
from agente import agenda, almacen, config, conversaciones, derivacion, proveedor, servidor, whatsapp
from agente.negocio import DIAS_BONITOS, DIAS_ES

NEG = servidor.NEG
CLIENTE = {"telefono": "51900000001", "nombre": "Valeria"}

app = FastAPI(title="Simulador del agente de citas")
buzon: list[dict[str, Any]] = []


class Entrada(BaseModel):
    texto: str = Field(max_length=1000)
    payload: str = Field(default="", max_length=40)


def preparar(carpeta: str | Path) -> None:
    """Base limpia, salida a Meta cortada y unas citas de otros clientes inventados."""
    almacen.cerrar_todo()
    conversaciones.reiniciar()
    config.DIR_DATOS = Path(carpeta)
    whatsapp._enviar = _al_buzon
    _reiniciar()


def _reiniciar() -> None:
    buzon.clear()
    conversaciones.reiniciar()
    con = almacen.conexion(NEG.slug)
    for tabla in ("citas", "chats", "derivaciones", "mensajes_vistos"):
        con.execute(f"DELETE FROM {tabla}")
    otros = [("Marco", "51900000002"), ("Lucía", "51900000003"), ("Andrés", "51900000004")]
    hoy, puestas = NEG.ahora().date(), 0
    for delta in range(1, 15):
        dia = hoy + timedelta(days=delta)
        libres = agenda.resumen_huecos(agenda.huecos_libres(NEG, dia))
        if not libres or puestas == len(otros):
            continue
        nombre, telefono = otros[puestas]
        servicio = NEG.servicios[(puestas + 1) % len(NEG.servicios)]["nombre"]
        agenda.agendar(NEG, dia, libres[min(3 + puestas, len(libres) - 1)], servicio, nombre, telefono)
        puestas += 1


def _al_buzon(carga: dict[str, Any]) -> dict[str, Any]:
    if carga.get("to") == CLIENTE["telefono"]:
        if carga["type"] == "text":
            _anotar("negocio", carga["text"]["body"])
        else:
            _anotar("negocio", *_plantilla(carga["template"]), tipo="plantilla")
    return {"ok": True}


def _plantilla(enviada: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    """Arma el texto como lo mostraría WhatsApp, con el texto declarado en el JSON."""
    declarada = next(p for p in NEG._crudo["plantillas"].values() if p["nombre"] == enviada["name"])
    texto, payloads = declarada["texto_para_aprobar_en_meta"], []
    for c in enviada.get("components", []):
        if c["type"] == "body":
            valores = [p["text"] for p in c["parameters"]]
            texto = re.sub(r"\{\{(\d+)\}\}", lambda m: valores[int(m.group(1)) - 1], texto)
        else:
            payloads.append(c["parameters"][0]["payload"])
    nombres = declarada.get("botones_para_aprobar_en_meta", [])
    return texto, [{"texto": n, "payload": p} for n, p in zip(nombres, payloads)]


def _anotar(de: str, texto: str, botones: list[dict[str, str]] | None = None, tipo: str = "texto") -> None:
    buzon.append({"de": de, "texto": texto, "botones": botones or [], "tipo": tipo,
                  "hora": NEG.ahora().strftime("%H:%M")})


@app.get("/")
def pagina() -> FileResponse:
    return FileResponse(Path(__file__).with_name("pagina.html"))


@app.post("/sim/mensaje")
async def mensaje(entrada: Entrada) -> dict[str, Any]:
    texto = entrada.texto.strip()
    if texto:
        _anotar("cliente", texto)
        m: dict[str, Any] = {"from": CLIENTE["telefono"], "id": f"wamid.{uuid.uuid4().hex}"}
        if entrada.payload:
            m |= {"type": "button", "button": {"text": texto, "payload": entrada.payload}}
        else:
            m |= {"type": "text", "text": {"body": texto}}
        await _entregar_como_meta(m)
    return estado()


async def _entregar_como_meta(m: dict[str, Any]) -> None:
    contacto = {"profile": {"name": CLIENTE["nombre"]}, "wa_id": CLIENTE["telefono"]}
    cuerpo = json.dumps(
        {"entry": [{"changes": [{"value": {"contacts": [contacto], "messages": [m]}}]}]}
    ).encode()
    firma = whatsapp.firmar(cuerpo, config.WHATSAPP_APP_SECRET)
    # En memoria, sin red. Espera también a la tarea en segundo plano del webhook.
    transporte = httpx.ASGITransport(app=servidor.app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://simulador") as c:
        r = await c.post("/webhook", content=cuerpo, headers={"X-Hub-Signature-256": firma})
    r.raise_for_status()


@app.post("/sim/recordatorio")
def recordatorio() -> dict[str, Any]:
    """Adelanta el recordatorio de 24 h de la próxima cita del cliente."""
    citas = agenda.citas_de(NEG, CLIENTE["telefono"])
    if citas:
        r = recordatorios.enviar(NEG, "24h", citas[0], NEG._crudo["plantillas"])
        if r["ok"]:
            almacen.actualizar_cita(NEG.slug, citas[0]["id"], rec_24h_enviado=1)
    return estado()


@app.post("/sim/devolver")
def devolver() -> dict[str, Any]:
    """La persona terminó de atender: el bot vuelve a contestar este chat."""
    conversaciones.obtener(NEG.slug, CLIENTE["telefono"]).reactivar()
    almacen.cerrar_derivaciones(NEG.slug, CLIENTE["telefono"])
    return estado()


@app.post("/sim/reiniciar")
def reiniciar() -> dict[str, Any]:
    _reiniciar()
    return estado()


@app.get("/sim/estado")
def estado() -> dict[str, Any]:
    chat = conversaciones.obtener(NEG.slug, CLIENTE["telefono"])
    return {
        "negocio": NEG.nombre_corto(),
        "cliente": CLIENTE["nombre"],
        "sin_ia": config.LLM_PROVEEDOR == "demo",
        "modelo": proveedor.perfil().modelo,
        "mensajes": buzon,
        "en_manos_de_persona": chat.esta_mudo(),
        "agenda": _agenda(),
        "pasos": _pasos(chat.historial),
        "derivaciones": [
            {"nombre": d["nombre"], "motivo": derivacion.MOTIVOS[d["motivo"]], "resumen": d["resumen"]}
            for d in almacen.derivaciones_abiertas(NEG.slug)
        ],
    }


def _agenda() -> list[dict[str, Any]]:
    hoy = NEG.ahora().date()
    dias: dict[str, dict[str, Any]] = {}
    for c in almacen.citas_entre(NEG.slug, hoy.isoformat(), (hoy + timedelta(days=21)).isoformat()):
        f = date.fromisoformat(c["fecha"])
        dia = dias.setdefault(c["fecha"], {
            "titulo": f"{DIAS_BONITOS[DIAS_ES[f.weekday()]].capitalize()} {f:%d/%m}", "citas": []})
        prof = NEG.profesional(c["profesional_id"])
        dia["citas"].append({
            "hora": c["hora"], "cliente": c["cliente"], "servicio": c["servicio"],
            "con": prof.nombre if prof else "", "confirmada": bool(c["confirmada_por_cliente"]),
            "propia": c["telefono"] == CLIENTE["telefono"],
        })
    return list(dias.values())


def _pasos(historial: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Las herramientas que se llamaron y si funcionaron, de la más nueva a la más vieja."""
    salidas = {m["tool_call_id"]: json.loads(m["content"]) for m in historial if m["role"] == "tool"}
    pasos = []
    for m in historial:
        for t in m.get("tool_calls") or []:
            r = salidas.get(t["id"], {})
            pasos.append({"herramienta": t["function"]["name"], "datos": t["function"]["arguments"],
                          "ok": r.get("ok", "error" not in r)})
    return pasos[::-1]
