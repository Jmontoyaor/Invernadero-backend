from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer

from ..tiempo import a_iso

# Fecha UTC serializada como ISO 8601 con "Z".
FechaUTC = Annotated[datetime, PlainSerializer(lambda d: a_iso(d), return_type=str, when_used="json")]


class ModeloORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)
