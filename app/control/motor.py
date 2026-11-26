"""Motor de control: evalua cada lectura nueva (en orden) contra los umbrales y crea comandos."""
import logging
import threading
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import select

from ..db.sesion import sesion
from ..modelos import Umbral
from ..modelos.comando import ORIGEN_REGLA
from ..tiempo import utcahora
from . import reglas
from .despachador import Despachador
from .reglas import Decision, EstadoDisparo

log = logging.getLogger("invernadero.control")


class MotorControl:
    def __init__(self, despachador: Despachador, reloj: Callable[[], datetime] = utcahora):
        self._desp = despachador
        self._reloj = reloj
        self._estado: dict[tuple[str, int], EstadoDisparo] = {}   # (dispositivo, umbral) -> estado
        self._ultimo_comando: dict[tuple[str, str], datetime] = {}  # (dispositivo, actuador) -> hora
        self._cerrojo = threading.Lock()

    def reiniciar(self) -> None:
        with self._cerrojo:
            self._estado.clear()
            self._ultimo_comando.clear()

    def evaluar(self, device_id: str, sensor: str, valor: float) -> list[dict]:
        """Evalua una lectura en orden. Devuelve los comandos creados."""
        with sesion() as s:
            candidatos = s.scalars(select(Umbral).where(
                Umbral.sensor == sensor, Umbral.active.is_(True),
                (Umbral.device_id == device_id) | (Umbral.device_id.is_(None)))).all()
            aplicables = [(u.id, u.min_value, u.max_value, u.hysteresis, u.action_low, u.action_high,
                           u.cooldown_s) for u in reglas.elegir_umbrales(candidatos, device_id)]
        creados = []
        for uid, minimo, maximo, hist, baja, alta, enfriamiento in aplicables:
            with self._cerrojo:
                previo = self._estado.get((device_id, uid), EstadoDisparo())
                decision, nuevo = reglas.evaluar(minimo, maximo, hist, valor, previo)
                accion = reglas.separar_accion(alta if decision == Decision.ALTO else
                                               baja if decision == Decision.BAJO else None)
                if decision == Decision.NINGUNA or accion is None:
                    self._estado[(device_id, uid)] = nuevo
                    continue
                actuador, val = accion
                ahora = self._reloj()
                ultimo = self._ultimo_comando.get((device_id, actuador))
                if ultimo is not None and ahora - ultimo < timedelta(seconds=enfriamiento):
                    # En enfriamiento: no se registra el disparo, asi se reintenta al terminar.
                    self._estado[(device_id, uid)] = (
                        EstadoDisparo(alto=False, bajo=nuevo.bajo) if decision == Decision.ALTO
                        else EstadoDisparo(alto=nuevo.alto, bajo=False))
                    log.info("%s/%s en enfriamiento, se omite %s:%s", device_id, actuador, actuador, val)
                    continue
                self._estado[(device_id, uid)] = nuevo
                self._ultimo_comando[(device_id, actuador)] = ahora
            creados.append(self._desp.crear_comando(device_id, actuador, val, ORIGEN_REGLA, uid))
            log.info("regla %s dispara %s -> %s:%s (valor %s)", uid, decision.value, actuador, val, valor)
        return creados
