"""Fixtures comunes: base SQLite en memoria, reloj falso y servicios aislados por prueba."""
from datetime import timedelta

import pytest

from app import servicios
from app.comunicacion import protocolo
from app.config import Ajustes
from app.db import semilla, sesion
from app.tiempo import utcahora

CLAVE = "INVERNADERO_KEY_2026"


class RelojFalso:
    def __init__(self):
        self.t = utcahora().replace(microsecond=0)

    def ahora(self):
        return self.t

    def avanzar(self, segundos: float):
        self.t += timedelta(seconds=segundos)


class TransporteFalso:
    """Registra las lineas que el despachador envia; no responde."""

    def __init__(self):
        self.enviadas: list[str] = []

    def iniciar(self, callback):
        pass

    def enviar(self, linea):
        self.enviadas.append(linea)

    def detener(self):
        pass


@pytest.fixture
def reloj():
    return RelojFalso()


@pytest.fixture
def svc(reloj):
    sesion.configurar("sqlite://")
    sesion.preparar_esquema()
    semilla.sembrar()
    s = servicios.construir(Ajustes(_env_file=None, serial="off", key=CLAVE), reloj=reloj.ahora, timeout_s=5.0)
    s.transporte = TransporteFalso()
    servicios.instalar(s)
    yield s
    servicios.instalar(None)
    sesion.cerrar()


def lectura(valores, seq=1, ts=0, dev="NODO-01", rssi=None, clave=CLAVE):
    return protocolo.construir_lectura(dev, seq, ts, valores, clave, rssi)


VALORES_OK = {"temp": 24.5, "hum": 71.2, "ph": 6.1, "ec": 1.8, "luz": 12000, "co2": 650, "suelo": 40}
