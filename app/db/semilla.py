"""Datos iniciales: tres nodos y umbrales globales por defecto (solo si la tabla devices esta vacia)."""
from sqlalchemy import func, select

from ..modelos import Dispositivo, Umbral
from .sesion import sesion

DISPOSITIVOS = (
    ("NODO-01", "Invernadero A - camas 1-4", "Invernadero A"),
    ("NODO-02", "Invernadero A - camas 5-8", "Invernadero A"),
    ("NODO-03", "Semillero", "Semillero"),
)

# (sensor, min, max, histeresis, accion_baja, accion_alta, cooldown_s)
UMBRALES = (
    ("ph", 5.5, 6.5, 0.1, "dosificador_base:5", "dosificador_acido:5", 120),
    ("temp", 15.0, 30.0, 1.0, "calefactor:ON", "ventilador:ON", 120),
    ("hum", 60.0, 85.0, 3.0, "nebulizador:ON", "ventilador:ON", 120),
    ("suelo", 30.0, 70.0, 5.0, "riego:ON", None, 120),
)


def sembrar() -> bool:
    """Devuelve True si sembro datos."""
    with sesion() as s:
        if s.scalar(select(func.count()).select_from(Dispositivo)):
            return False
        for id_, nombre, zona in DISPOSITIVOS:
            s.add(Dispositivo(id=id_, name=nombre, zone=zona, active=True))
        for sensor, minimo, maximo, hist, baja, alta, enfriamiento in UMBRALES:
            s.add(Umbral(device_id=None, sensor=sensor, min_value=minimo, max_value=maximo,
                         hysteresis=hist, action_low=baja, action_high=alta,
                         cooldown_s=enfriamiento, active=True))
        return True
