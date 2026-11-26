"""Validacion de rangos fisicos por sensor. Campo por campo: lo invalido se descarta con su motivo."""
from dataclasses import dataclass, field

# sensor -> (minimo, maximo, unidad)
RANGOS: dict[str, tuple[float, float, str]] = {
    "temp": (-10.0, 60.0, "°C"),
    "hum": (0.0, 100.0, "%"),
    "ph": (0.0, 14.0, "pH"),
    "ec": (0.0, 10.0, "mS/cm"),
    "luz": (0.0, 200000.0, "lx"),
    "co2": (0.0, 10000.0, "ppm"),
    "suelo": (0.0, 100.0, "%"),
}


@dataclass
class ResultadoValidacion:
    validos: dict[str, float] = field(default_factory=dict)
    descartados: list[tuple[str, str]] = field(default_factory=list)   # (sensor, motivo)

    @property
    def rechazada(self) -> bool:
        return not self.validos

    def motivo(self) -> str:
        return "; ".join(f"{k}: {m}" for k, m in self.descartados)


def unidad_de(sensor: str) -> str:
    return RANGOS[sensor][2] if sensor in RANGOS else ""


def validar(valores: dict[str, float]) -> ResultadoValidacion:
    res = ResultadoValidacion()
    for sensor, valor in valores.items():
        if sensor not in RANGOS:
            res.descartados.append((sensor, "sensor desconocido"))
            continue
        minimo, maximo, unidad = RANGOS[sensor]
        if not (minimo <= valor <= maximo):       # tambien descarta NaN e infinitos
            res.descartados.append((sensor, f"valor {valor} fuera de rango {minimo}..{maximo} {unidad}"))
            continue
        res.validos[sensor] = valor
    return res
