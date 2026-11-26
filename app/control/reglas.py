"""Reglas de umbral como funciones puras (sin base de datos ni reloj)."""
from dataclasses import dataclass
from enum import Enum


class Decision(str, Enum):
    NINGUNA = "NONE"
    BAJO = "LOW"
    ALTO = "HIGH"


@dataclass(frozen=True)
class EstadoDisparo:
    """Que lados ya dispararon y siguen "desarmados" hasta que el valor vuelva dentro de la banda."""
    alto: bool = False
    bajo: bool = False


def evaluar(minimo: float | None, maximo: float | None, histeresis: float,
            valor: float, estado: EstadoDisparo) -> tuple[Decision, EstadoDisparo]:
    """Decide si `valor` dispara la regla y devuelve el nuevo estado.

    Tras disparar ALTO no vuelve a disparar hasta que valor <= maximo - histeresis (rearmado).
    Igual para BAJO con valor >= minimo + histeresis.
    """
    alto, bajo = estado.alto, estado.bajo
    if alto and maximo is not None and valor <= maximo - histeresis:
        alto = False
    if bajo and minimo is not None and valor >= minimo + histeresis:
        bajo = False

    decision = Decision.NINGUNA
    if maximo is not None and valor > maximo and not alto:
        decision, alto = Decision.ALTO, True
    elif minimo is not None and valor < minimo and not bajo:
        decision, bajo = Decision.BAJO, True
    return decision, EstadoDisparo(alto, bajo)


def separar_accion(accion: str | None) -> tuple[str, str] | None:
    """"dosificador_acido:5" -> ("dosificador_acido", "5"). None si no hay accion valida."""
    if not accion or ":" not in accion:
        return None
    actuador, _, valor = accion.partition(":")
    actuador, valor = actuador.strip(), valor.strip()
    return (actuador, valor) if actuador and valor else None


def elegir_umbrales(umbrales: list, device_id: str) -> list:
    """Umbrales activos aplicables: los propios del dispositivo reemplazan a los globales."""
    activos = [u for u in umbrales if u.active]
    propios = [u for u in activos if u.device_id == device_id]
    return propios or [u for u in activos if u.device_id is None]
