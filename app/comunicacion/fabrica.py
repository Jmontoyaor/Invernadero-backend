"""Elige el transporte segun INVERNADERO_SERIAL: off | sim | auto | ruta del puerto."""
from ..config import Ajustes


def crear_transporte(ajustes: Ajustes):
    modo = ajustes.serial.strip()
    if modo.lower() in ("", "off"):
        return None
    if modo.lower() == "sim":
        from .simulador import SimuladorGateway
        return SimuladorGateway(ajustes.key, semilla=ajustes.sim_semilla,
                                periodo_lectura_s=ajustes.sim_periodo_lectura_s,
                                periodo_latido_s=ajustes.sim_periodo_latido_s)
    from .serial_lector import LectorSerial
    return LectorSerial("auto" if modo.lower() == "auto" else modo, ajustes.baudios)
