from pydantic import BaseModel, Field, model_validator

from .comun import ModeloORM


class UmbralBase(BaseModel):
    device_id: str | None = Field(default=None, description="null = umbral global")
    sensor: str
    min_value: float | None = None
    max_value: float | None = None
    hysteresis: float = Field(default=0.0, ge=0)
    action_low: str | None = Field(default=None, examples=["riego:ON"])
    action_high: str | None = Field(default=None, examples=["dosificador_acido:5"])
    cooldown_s: int = Field(default=60, ge=0)
    active: bool = True

    @model_validator(mode="after")
    def _banda_coherente(self):
        if self.min_value is not None and self.max_value is not None and self.min_value >= self.max_value:
            raise ValueError("min_value debe ser menor que max_value")
        for accion in (self.action_low, self.action_high):
            if accion is not None and (":" not in accion or not accion.split(":", 1)[0]
                                       or not accion.split(":", 1)[1]):
                raise ValueError("las acciones tienen la forma 'actuador:valor'")
        return self


class UmbralCrear(UmbralBase):
    pass


class UmbralSalida(UmbralBase, ModeloORM):
    id: int
