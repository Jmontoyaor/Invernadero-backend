from pydantic import BaseModel, Field

from .comun import FechaUTC, ModeloORM


class ComandoCrear(BaseModel):
    device_id: str
    actuator: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9_\-]+$", examples=["riego"])
    value: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_.\-]+$", examples=["ON"])


class ComandoSalida(ModeloORM):
    id: int
    cmd_id: int
    device_id: str
    actuator: str
    value: str
    origin: str
    threshold_id: int | None = None
    status: str
    attempts: int
    created_at: FechaUTC
    sent_at: FechaUTC | None = None
    acked_at: FechaUTC | None = None
    detail: str | None = None
