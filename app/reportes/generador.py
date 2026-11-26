"""Reporte por periodo: resumen por dispositivo y sensor, % fuera de umbral y comandos por estado/actuador."""
import csv
import io
from collections import defaultdict
from datetime import datetime, timedelta

from sqlalchemy import select

from ..control import reglas
from ..db.sesion import sesion
from ..modelos import Comando, Lectura, Umbral
from ..tiempo import a_utc_ingenuo, utcahora

COLUMNAS_CSV = ["kind", "device_id", "sensor", "unit", "count", "min", "max", "avg", "last",
                "pct_out_of_threshold", "actuator", "status"]


def generar(desde: datetime | None = None, hasta: datetime | None = None,
            device_id: str | None = None) -> dict:
    hasta = a_utc_ingenuo(hasta) if hasta else utcahora()
    desde = a_utc_ingenuo(desde) if desde else hasta - timedelta(hours=24)

    with sesion() as s:
        q = select(Lectura).where(Lectura.ts >= desde, Lectura.ts <= hasta).order_by(Lectura.ts, Lectura.id)
        qc = select(Comando).where(Comando.created_at >= desde, Comando.created_at <= hasta)
        if device_id:
            q, qc = q.where(Lectura.device_id == device_id), qc.where(Comando.device_id == device_id)
        lecturas = s.scalars(q).all()
        comandos = s.scalars(qc).all()
        umbrales = s.scalars(select(Umbral)).all()

        grupos: dict[tuple[str, str], list[Lectura]] = defaultdict(list)
        for r in lecturas:
            grupos[(r.device_id, r.sensor)].append(r)

        resumen = []
        for (dev, sensor), filas in sorted(grupos.items()):
            valores = [r.value for r in filas]
            aplicables = [u for u in reglas.elegir_umbrales([u for u in umbrales if u.sensor == sensor], dev)]
            pct = None
            if aplicables:
                u = aplicables[0]
                fuera = sum(1 for v in valores if (u.min_value is not None and v < u.min_value)
                            or (u.max_value is not None and v > u.max_value))
                pct = round(100.0 * fuera / len(valores), 2)
            resumen.append({"device_id": dev, "sensor": sensor, "unit": filas[-1].unit, "count": len(valores),
                            "min": min(valores), "max": max(valores),
                            "avg": round(sum(valores) / len(valores), 4), "last": valores[-1],
                            "pct_out_of_threshold": pct})

        cuenta: dict[tuple[str, str, str], int] = defaultdict(int)
        por_estado: dict[str, int] = defaultdict(int)
        for c in comandos:
            cuenta[(c.device_id, c.actuator, c.status)] += 1
            por_estado[c.status] += 1
        cmds = [{"device_id": d, "actuator": a, "status": st, "count": n}
                for (d, a, st), n in sorted(cuenta.items())]

    return {"since": desde, "until": hasta, "device_id": device_id, "readings": resumen,
            "commands": cmds, "commands_by_status": dict(por_estado)}


def a_csv(reporte: dict) -> str:
    """Tabla unica: kind = reading_summary | command_summary."""
    sal = io.StringIO()
    w = csv.DictWriter(sal, fieldnames=COLUMNAS_CSV, lineterminator="\n")
    w.writeheader()
    for r in reporte["readings"]:
        w.writerow({"kind": "reading_summary", **r})
    for c in reporte["commands"]:
        w.writerow({"kind": "command_summary", **c})
    return sal.getvalue()
