from pydantic import BaseModel, Field

from .comun import FechaUTC, ModeloORM


class DispositivoCrear(BaseModel):
    id: str = Field(min_length=1, max_length=64, examples=["NODO-04"])
    name: str = ""
    zone: str = ""
    active: bool = True


class DispositivoActualizar(BaseModel):
    name: str | None = None
    zone: str | None = None
    active: bool | None = None


class UltimoValor(BaseModel):
    value: float
    unit: str
    ts: FechaUTC
    out_of_order: bool = False


class DispositivoSalida(ModeloORM):
    id: str
    name: str
    zone: str
    active: bool
    last_seen: FechaUTC | None = None
    battery_mv: int | None = None
    rssi: int | None = None
    created_at: FechaUTC
    link: str = "OFFLINE"                          # ONLINE | OFFLINE
    latest: dict[str, UltimoValor] = {}
