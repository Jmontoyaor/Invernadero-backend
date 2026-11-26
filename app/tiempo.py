"""Utilidades de tiempo. Todo el sistema guarda fechas como UTC "ingenuo" (sin tzinfo)."""
from datetime import datetime, timezone


def utcahora() -> datetime:
    """Hora actual en UTC, sin tzinfo."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def a_utc_ingenuo(fecha: datetime) -> datetime:
    """Convierte cualquier datetime a UTC sin tzinfo (los ingenuos se asumen UTC)."""
    if fecha.tzinfo is not None:
        return fecha.astimezone(timezone.utc).replace(tzinfo=None)
    return fecha


def a_iso(fecha: datetime | None) -> str | None:
    """ISO 8601 con sufijo Z (para que el navegador lo interprete como UTC)."""
    if fecha is None:
        return None
    return a_utc_ingenuo(fecha).isoformat() + "Z"


def desde_epoch(segundos: float) -> datetime:
    return datetime.fromtimestamp(segundos, tz=timezone.utc).replace(tzinfo=None)


def a_epoch(fecha: datetime) -> float:
    return a_utc_ingenuo(fecha).replace(tzinfo=timezone.utc).timestamp()
