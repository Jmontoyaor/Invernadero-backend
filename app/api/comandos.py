from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from .. import servicios
from ..db.sesion import sesion
from ..esquemas.comandos import ComandoCrear, ComandoSalida
from ..modelos import Comando, Dispositivo
from ..modelos.comando import ORIGEN_MANUAL

router = APIRouter(prefix="/api/commands", tags=["comandos"])


@router.get("", response_model=list[ComandoSalida])
def listar(device_id: str | None = None, status: str | None = None, limit: int = Query(100, ge=1, le=2000)):
    q = select(Comando).order_by(Comando.id.desc()).limit(limit)
    if device_id:
        q = q.where(Comando.device_id == device_id)
    if status:
        q = q.where(Comando.status == status.upper())
    with sesion() as s:
        return [ComandoSalida.model_validate(c) for c in s.scalars(q)]


@router.post("", response_model=ComandoSalida, status_code=201)
def crear_manual(cuerpo: ComandoCrear):
    """Comando manual: pasa por el despachador (envio, ACK, reintentos) igual que los de regla."""
    with sesion() as s:
        d = s.get(Dispositivo, cuerpo.device_id)
        if d is None:
            raise HTTPException(404, "dispositivo no encontrado")
        if not d.active:
            raise HTTPException(409, "dispositivo inactivo")
    datos = servicios.obtener().despachador.crear_comando(cuerpo.device_id, cuerpo.actuator,
                                                         cuerpo.value, ORIGEN_MANUAL)
    return ComandoSalida.model_validate(datos)
