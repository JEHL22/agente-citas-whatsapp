"""La agenda del negocio en la terminal, y los clientes que esperan a una persona.

    python ver_agenda.py            # hoy y los 6 días siguientes
    python ver_agenda.py --dias 14
"""

import argparse
from datetime import date, timedelta

from agente import almacen, consola, derivacion, negocio as mod_negocio
from agente.negocio import DIAS_BONITOS, DIAS_ES

consola.preparar()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--negocio", default=None)
    ap.add_argument("--dias", type=int, default=7)
    args = ap.parse_args()

    neg = mod_negocio.cargar(args.negocio)
    hoy = neg.ahora().date()
    hasta = hoy + timedelta(days=args.dias - 1)
    varios = len(neg.lista_profesionales()) > 1

    print(f"\n  AGENDA · {neg.nombre_corto()}")
    print(f"  {neg.direccion}\n")

    citas = almacen.citas_entre(neg.slug, hoy.isoformat(), hasta.isoformat())
    por_dia: dict[str, list[dict]] = {}
    for c in citas:
        por_dia.setdefault(c["fecha"], []).append(c)

    for fecha_iso in sorted(por_dia):
        dia = date.fromisoformat(fecha_iso)
        delta = (dia - hoy).days
        etiqueta = "HOY" if delta == 0 else ("MAÑANA" if delta == 1 else "")
        titulo = f"{DIAS_BONITOS[DIAS_ES[dia.weekday()]].upper()} {dia:%d/%m}"
        print(f"  {titulo}{'  · ' + etiqueta if etiqueta else ''}")
        for c in sorted(por_dia[fecha_iso], key=lambda c: c["hora"]):
            prof = neg.profesional(c["profesional_id"])
            quien = f"  [{prof.nombre}]" if varios and prof else ""
            marcas = []
            if c["confirmada_por_cliente"]:
                marcas.append("confirmó ✓")
            elif c["rec_24h_enviado"]:
                marcas.append("recordado")
            extra = f"   ({', '.join(marcas)})" if marcas else ""
            print(f"    {c['hora']}  {c['cliente']:<18} {c['servicio']}{quien}{extra}")
        print()

    if not citas:
        print("  (sin citas registradas en este periodo)\n")
    else:
        print(f"  {len(citas)} cita(s) registradas.\n")

    esperan = almacen.derivaciones_abiertas(neg.slug)
    if esperan:
        print("  ESPERAN A UNA PERSONA")
        for d in esperan:
            print(f"    {d['nombre'] or 'Cliente'} (+{d['telefono']}): "
                  f"{derivacion.MOTIVOS.get(d['motivo'], d['motivo'])}. {d['resumen']}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
