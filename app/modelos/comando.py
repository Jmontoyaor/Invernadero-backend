from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ..tiempo import utcahora
from .base import Base

ORIGEN_REGLA = "RULE"
ORIGEN_MANUAL = "MANUAL"

PENDIENTE = "PENDING"
ENVIADO = "SENT"
CONFIRMADO = "CONFIRMED"
FALLIDO = "FAILED"
ERROR = "ERROR"


class Comando(Base):
    __tablename__ = "commands"
    __table_args__ = (UniqueConstraint("device_id", "cmd_id", name="uq_commands_device_cmd"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cmd_id: Mapped[int] = mapped_column(Integer)                  # contador por dispositivo (va en la trama)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"))
    actuator: Mapped[str] = mapped_column(String(48))
    value: Mapped[str] = mapped_column(String(32))
    origin: Mapped[str] = mapped_column(String(12))               # RULE | MANUAL
    threshold_id: Mapped[int | None] = mapped_column(ForeignKey("thresholds.id"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default=PENDIENTE)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcahora)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    acked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    detail: Mapped[str | None] = mapped_column(String(200), nullable=True)
