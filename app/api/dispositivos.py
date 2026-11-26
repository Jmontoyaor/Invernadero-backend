from datetime import timedelta

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from .. import servicios
from ..db.sesion import sesion
from ..esquemas.dispositivos import DispositivoActualizar, DispositivoCrear, DispositivoSalida, UltimoValor
from ..ingesta.validador import RANGOS
from ..modelos import Dispositivo, Lectura
from ..tiempo import utcahora

router = APIRouter(prefix="/api/devices", tags=["dispositivos"])


def _salida(s, d: Dispositivo, umbral_offline_s: float) -> DispositivoSalida:
    ultimos = {}
    for sensor in RANGOS:
        r = s.scalars(select(Lectura).where(Lectura.device_id == d.id, Lectura.sensor == sensor,
                                            Lectura.out_of_order.is_(False))
                      .order_by(Lectura.ts.desc(), Lectura.id.desc()).limit(1)).first()
        if r:
            ultimos[sensor] = UltimoValor(value=r.value, unit=r.unit, ts=r.ts, out_of_order=r.out_of_order)
    en_linea = d.last_seen is not None and utcahora() - d.last_seen < timedelta(seconds=umbral_offline_s)
    base = DispositivoSalida.model_validate(d)
    return base.model_copy(update={"link": "ONLINE" if en_linea else "OFFLINE", "latest": ultimos})


@router.get("", response_model=list[DispositivoSalida])
def listar():
    limite = servicios.obtener().ajustes.offline_tras_s
    with sesion() as s:
        return [_salida(s, d, limite) for d in s.scalars(select(Dispositivo).order_by(Dispositivo.id))]


@router.post("", response_model=DispositivoSalida, status_code=201)
def crear(cuerpo: DispositivoCrear):
    with sesion() as s:
        if s.get(Dispositivo, cuerpo.id):
            raise HTTPException(409, f"el dispositivo {cuerpo.id} ya existe")
        d = Dispositivo(**cuerpo.model_dump())
        s.add(d)
        s.flush()
        return _salida(s, d, servicios.obtener().ajustes.offline_tras_s)


@router.patch("/{device_id}", response_model=DispositivoSalida)
def actualizar(device_id: str, cuerpo: DispositivoActualizar):
    with sesion() as s:
        d = s.get(Dispositivo, device_id)
        if d is None:
            raise HTTPException(404, "dispositivo no encontrado")
        for k, v in cuerpo.model_dump(exclude_unset=True).items():
            if v is not None:
                setattr(d, k, v)
        s.flush()
        return _salida(s, d, servicios.obtener().ajustes.offline_tras_s)
