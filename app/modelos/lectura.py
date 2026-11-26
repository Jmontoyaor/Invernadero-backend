from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .base import Base


class Lectura(Base):
    __tablename__ = "readings"
    __table_args__ = (
        UniqueConstraint("device_id", "seq", "boot", "sensor", name="uq_readings_device_seq_boot_sensor"),
        Index("ix_readings_device_sensor_ts", "device_id", "sensor", "ts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"))
    seq: Mapped[int] = mapped_column(Integer)
    boot: Mapped[int] = mapped_column(Integer, default=1)
    ts: Mapped[datetime] = mapped_column(DateTime)                 # hora efectiva
    ts_device: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ts_received: Mapped[datetime] = mapped_column(DateTime)
    offset_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    sensor: Mapped[str] = mapped_column(String(32))
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(16), default="")
    out_of_order: Mapped[bool] = mapped_column(Boolean, default=False)
    is_synthetic: Mapped[bool] = mapped_column(Boolean, default=False)
