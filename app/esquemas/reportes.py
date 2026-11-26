from pydantic import BaseModel

from .comun import FechaUTC


class ResumenSensor(BaseModel):
    device_id: str
    sensor: str
    unit: str
    count: int
    min: float
    max: float
    avg: float
    last: float
    pct_out_of_threshold: float | None = None      # null si no hay umbral aplicable


class ResumenComandos(BaseModel):
    device_id: str
    actuator: str
    status: str
    count: int


class ReporteSalida(BaseModel):
    since: FechaUTC
    until: FechaUTC
    device_id: str | None = None
    readings: list[ResumenSensor]
    commands: list[ResumenComandos]
    commands_by_status: dict[str, int]
