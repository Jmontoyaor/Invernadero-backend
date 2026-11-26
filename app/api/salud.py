from fastapi import APIRouter
from sqlalchemy import func, select

from .. import servicios
from ..db.sesion import obtener_motor, sesion
from ..esquemas.salud import SaludSalida
from ..modelos import Dispositivo
from ..tiempo import utcahora

router = APIRouter(prefix="/api", tags=["salud"])


@router.get("/health", response_model=SaludSalida)
def salud():
    svc = servicios.obtener()
    with sesion() as s:
        n = s.scalar(select(func.count()).select_from(Dispositivo))
    return {"ok": True, "transport": svc.ajustes.serial, "transport_active": svc.transporte is not None,
            "database": obtener_motor().url.get_backend_name(), "devices": n, "now": utcahora(),
            "version": "0.1.0"}
