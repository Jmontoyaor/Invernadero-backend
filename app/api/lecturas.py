from datetime import datetime

from fastapi import APIRouter, Query
from sqlalchemy import select

from ..db.sesion import sesion
from ..esquemas.lecturas import LecturaSalida, LineaCruda, ResultadoSalida
from ..ingesta import procesador
from ..modelos import Lectura
from ..tiempo import a_utc_ingenuo

router = APIRouter(prefix="/api/readings", tags=["lecturas"])


@router.get("", response_model=list[LecturaSalida])
def listar(device_id: str | None = None, sensor: str | None = None, since: datetime | None = None,
           limit: int = Query(500, ge=1, le=10000)):
    q = select(Lectura).order_by(Lectura.ts.desc(), Lectura.id.desc()).limit(limit)
    if device_id:
        q = q.where(Lectura.device_id == device_id)
    if sensor:
        q = q.where(Lectura.sensor == sensor)
    if since:
        q = q.where(Lectura.ts >= a_utc_ingenuo(since))
    with sesion() as s:
        return [LecturaSalida.model_validate(r) for r in s.scalars(q)]


@router.post("/raw", response_model=ResultadoSalida)
def ingresar_linea(cuerpo: LineaCruda):
    """Procesa una linea cruda del gateway, igual que si llegara por el puerto serie."""
    return procesador.procesar_linea(cuerpo.line, sintetico=cuerpo.synthetic).a_dict()
