from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from .. import servicios
from ..db.sesion import sesion
from ..esquemas.umbrales import UmbralCrear, UmbralSalida
from ..ingesta.validador import RANGOS
from ..modelos import Comando, Dispositivo, Umbral

router = APIRouter(prefix="/api/thresholds", tags=["umbrales"])


def _validar_referencias(s, cuerpo: UmbralCrear) -> None:
    if cuerpo.sensor not in RANGOS:
        raise HTTPException(422, f"sensor desconocido: {cuerpo.sensor}")
    if cuerpo.device_id is not None and s.get(Dispositivo, cuerpo.device_id) is None:
        raise HTTPException(404, f"dispositivo {cuerpo.device_id} no encontrado")


@router.get("", response_model=list[UmbralSalida])
def listar(device_id: str | None = None, sensor: str | None = None):
    q = select(Umbral).order_by(Umbral.sensor, Umbral.id)
    if device_id:
        q = q.where(Umbral.device_id == device_id)
    if sensor:
        q = q.where(Umbral.sensor == sensor)
    with sesion() as s:
        return [UmbralSalida.model_validate(u) for u in s.scalars(q)]


@router.post("", response_model=UmbralSalida, status_code=201)
def crear(cuerpo: UmbralCrear):
    with sesion() as s:
        _validar_referencias(s, cuerpo)
        u = Umbral(**cuerpo.model_dump())
        s.add(u)
        s.flush()
        salida = UmbralSalida.model_validate(u)
    servicios.obtener().motor.reiniciar()
    return salida


@router.put("/{umbral_id}", response_model=UmbralSalida)
def reemplazar(umbral_id: int, cuerpo: UmbralCrear):
    with sesion() as s:
        u = s.get(Umbral, umbral_id)
        if u is None:
            raise HTTPException(404, "umbral no encontrado")
        _validar_referencias(s, cuerpo)
        for k, v in cuerpo.model_dump().items():
            setattr(u, k, v)
        s.flush()
        salida = UmbralSalida.model_validate(u)
    servicios.obtener().motor.reiniciar()
    return salida


@router.delete("/{umbral_id}", status_code=204)
def borrar(umbral_id: int):
    with sesion() as s:
        u = s.get(Umbral, umbral_id)
        if u is None:
            raise HTTPException(404, "umbral no encontrado")
        # Los comandos ya emitidos por esta regla conservan su historial sin la referencia.
        for c in s.scalars(select(Comando).where(Comando.threshold_id == umbral_id)):
            c.threshold_id = None
        s.delete(u)
    servicios.obtener().motor.reiniciar()
