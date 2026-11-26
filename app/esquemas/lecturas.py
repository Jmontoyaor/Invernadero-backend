from pydantic import BaseModel

from .comun import FechaUTC, ModeloORM


class LecturaSalida(ModeloORM):
    id: int
    device_id: str
    seq: int
    boot: int
    ts: FechaUTC
    ts_device: FechaUTC | None = None
    ts_received: FechaUTC
    offset_s: float | None = None
    sensor: str
    value: float
    unit: str
    out_of_order: bool
    is_synthetic: bool


class LineaCruda(BaseModel):
    line: str
    synthetic: bool = False


class DescarteSalida(BaseModel):
    sensor: str
    reason: str


class ResultadoSalida(BaseModel):
    status: str                      # DISCARDED | REJECTED | HEARTBEAT | DUPLICATE | ACCEPTED | ACK
    device_id: str | None = None
    reason: str | None = None
    readings: int = 0
    out_of_order: bool = False
    dropped: list[DescarteSalida] = []
    commands: list[int] = []
