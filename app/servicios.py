"""Contenedor de servicios compartidos (bus, sincronizador, despachador, motor, transporte)."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from .api.tiempo_real import BusEventos
from .comunicacion.sincronizacion import Sincronizador
from .config import Ajustes, obtener_ajustes
from .control.despachador import Despachador
from .control.motor import MotorControl
from .tiempo import utcahora


class TransporteNoDisponible(RuntimeError):
    pass


@dataclass
class Servicios:
    ajustes: Ajustes
    bus: BusEventos
    sync: Sincronizador
    despachador: Despachador
    motor: MotorControl
    transporte: Any = field(default=None)       # objeto con iniciar/enviar/detener

    def enviar(self, linea: str) -> None:
        if self.transporte is None:
            raise TransporteNoDisponible("no hay transporte activo (INVERNADERO_SERIAL=off)")
        self.transporte.enviar(linea)


def construir(ajustes: Ajustes | None = None, reloj: Callable[[], datetime] = utcahora,
              timeout_s: float | None = None) -> Servicios:
    ajustes = ajustes or obtener_ajustes()
    bus = BusEventos()
    desp = Despachador(ajustes.key, bus, timeout_s=timeout_s if timeout_s is not None else ajustes.ack_timeout_s,
                       max_intentos=ajustes.ack_intentos, reloj=reloj)
    svc = Servicios(ajustes=ajustes, bus=bus, sync=Sincronizador(reloj), despachador=desp,
                    motor=MotorControl(desp, reloj))
    desp.enviar = svc.enviar
    return svc


_actual: Servicios | None = None


def obtener() -> Servicios:
    global _actual
    if _actual is None:
        _actual = construir()
    return _actual


def instalar(svc: Servicios | None) -> None:
    global _actual
    _actual = svc
