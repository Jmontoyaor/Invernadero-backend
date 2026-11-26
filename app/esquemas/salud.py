from pydantic import BaseModel

from .comun import FechaUTC


class SaludSalida(BaseModel):
    ok: bool
    transport: str                    # off | sim | auto | ruta
    transport_active: bool
    database: str                     # sqlite | postgresql
    devices: int
    now: FechaUTC
    version: str
