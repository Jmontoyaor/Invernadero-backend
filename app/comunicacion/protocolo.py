"""Protocolo de tramas v1 (ver docs/protocolo.md).

Lineas ASCII con campos separados por `|`. El penultimo campo (antes del RSSI opcional que agrega
el gateway) es el HMAC8: los 8 primeros hex de HMAC-SHA256(clave, campos anteriores unidos con `|`).
"""
import hmac
import re
from dataclasses import dataclass, field
from hashlib import sha256

VERSION = "1"
# Tolera basura antes de la trama (por ejemplo un byte suelto del puerto serie).
_TRAMA = re.compile(r"V(\d+)\|([A-Z])\|[^\r\n]*")

# Campos sin contar el RSSI opcional: tipo -> cantidad (incluye "V1", tipo y HMAC).
_LARGO = {"R": 7, "H": 7, "A": 6}


class TramaInvalida(ValueError):
    """La linea parece una trama pero no cumple el protocolo (el mensaje es el motivo)."""


@dataclass
class _Base:
    device_id: str
    hmac_recibido: str = ""
    firmado: str = ""            # texto sobre el que se calculo el HMAC
    rssi: int | None = None


@dataclass
class TramaLectura(_Base):
    seq: int = 0
    ts: int = 0
    valores: dict[str, float] = field(default_factory=dict)
    tipo = "R"

    def campos(self) -> list[str]:
        carga = ";".join(f"{k}={_num(v)}" for k, v in self.valores.items())
        return ["V1", "R", self.device_id, str(self.seq), str(self.ts), carga]


@dataclass
class TramaLatido(_Base):
    seq: int = 0
    ts: int = 0
    bateria_mv: int = 0
    tipo = "H"

    def campos(self) -> list[str]:
        return ["V1", "H", self.device_id, str(self.seq), str(self.ts), str(self.bateria_mv)]


@dataclass
class TramaAck(_Base):
    cmd_id: int = 0
    estado: str = "OK"           # OK | ERR
    tipo = "A"

    def campos(self) -> list[str]:
        return ["V1", "A", self.device_id, str(self.cmd_id), self.estado]


@dataclass
class TramaComando(_Base):
    cmd_id: int = 0
    actuador: str = ""
    valor: str = ""
    tipo = "C"

    def campos(self) -> list[str]:
        return ["V1", "C", self.device_id, str(self.cmd_id), self.actuador, self.valor]


def _num(v: float) -> str:
    return repr(float(v)) if not float(v).is_integer() else str(int(v))


def calcular_hmac(clave: str, texto: str) -> str:
    """Primeros 8 hex de HMAC-SHA256(clave, texto)."""
    return hmac.new(clave.encode(), texto.encode(), sha256).hexdigest()[:8]


def a_linea(trama, clave: str, rssi: int | None = None) -> str:
    """Serializa una trama firmandola con `clave`. Sin salto de linea final."""
    firmado = "|".join(trama.campos())
    linea = f"{firmado}|{calcular_hmac(clave, firmado)}"
    return f"{linea}|{rssi}" if rssi is not None else linea


def construir_lectura(device_id, seq, ts, valores, clave, rssi=None) -> str:
    return a_linea(TramaLectura(device_id, seq=seq, ts=ts, valores=valores), clave, rssi)


def construir_latido(device_id, seq, ts, bateria_mv, clave, rssi=None) -> str:
    return a_linea(TramaLatido(device_id, seq=seq, ts=ts, bateria_mv=bateria_mv), clave, rssi)


def construir_ack(device_id, cmd_id, estado, clave, rssi=None) -> str:
    return a_linea(TramaAck(device_id, cmd_id=cmd_id, estado=estado), clave, rssi)


def construir_comando(device_id, cmd_id, actuador, valor, clave) -> str:
    """Linea de bajada backend -> nodo. Sin salto de linea (el transporte lo agrega)."""
    return a_linea(TramaComando(device_id, cmd_id=cmd_id, actuador=actuador, valor=str(valor)), clave)


def es_diagnostico(linea: str) -> bool:
    return linea.strip().startswith("#")


def verificar_hmac(trama, clave: str) -> bool:
    """Comparacion en tiempo constante contra el HMAC calculado sobre `trama.firmado`."""
    esperado = calcular_hmac(clave, trama.firmado)
    return hmac.compare_digest(esperado.encode(), trama.hmac_recibido.lower().encode())


def _entero(texto: str, nombre: str, minimo=0, maximo=None) -> int:
    try:
        n = int(texto)
    except ValueError:
        raise TramaInvalida(f"{nombre} no es entero: {texto!r}") from None
    if n < minimo or (maximo is not None and n > maximo):
        raise TramaInvalida(f"{nombre} fuera de rango: {n}")
    return n


def _parsear_carga(texto: str) -> dict[str, float]:
    valores: dict[str, float] = {}
    for par in filter(None, texto.split(";")):
        clave, sep, bruto = par.partition("=")
        if not sep or not clave.strip():
            raise TramaInvalida(f"par de sensor mal formado: {par!r}")
        try:
            valores[clave.strip()] = float(bruto)
        except ValueError:
            raise TramaInvalida(f"valor no numerico para {clave.strip()}: {bruto!r}") from None
    if not valores:
        raise TramaInvalida("la trama de lectura no trae sensores")
    return valores


def parsear(linea: str):
    """Interpreta una linea del puerto serie.

    Devuelve None si no hay trama (linea vacia, diagnostico `#`, texto ajeno) y lanza
    `TramaInvalida` con el motivo si la trama existe pero esta mal formada o es de otra version.
    El HMAC NO se verifica aqui: usar `verificar_hmac` una vez que se conoce el dispositivo.
    """
    if not linea or es_diagnostico(linea):
        return None
    m = _TRAMA.search(linea)
    if not m:
        return None
    if m.group(1) != VERSION:
        raise TramaInvalida(f"version de protocolo no soportada: V{m.group(1)}")
    tipo = m.group(2)
    campos = m.group(0).strip().split("|")
    if tipo == "C":
        largo = 7                           # V1|C|DEV|CMD|ACT|VAL|HMAC (sin RSSI en bajada)
        if len(campos) != largo:
            raise TramaInvalida(f"comando con {len(campos)} campos, se esperaban {largo}")
        rssi = None
    elif tipo in _LARGO:
        base = _LARGO[tipo]
        if len(campos) == base + 1:
            rssi = _entero(campos.pop(), "rssi", minimo=-300, maximo=300)
        elif len(campos) == base:
            rssi = None
        else:
            raise TramaInvalida(f"trama {tipo} con {len(campos)} campos, se esperaban {base} (+RSSI opcional)")
    else:
        raise TramaInvalida(f"tipo de trama desconocido: {tipo}")

    hmac_recibido = campos[-1]
    if not re.fullmatch(r"[0-9a-fA-F]{8}", hmac_recibido):
        raise TramaInvalida(f"HMAC mal formado: {hmac_recibido!r}")
    firmado = "|".join(campos[:-1])
    comun = dict(device_id=campos[2], hmac_recibido=hmac_recibido, firmado=firmado, rssi=rssi)
    if not comun["device_id"]:
        raise TramaInvalida("device_id vacio")

    if tipo == "R":
        return TramaLectura(seq=_entero(campos[3], "seq", 0, 65535), ts=_entero(campos[4], "ts"),
                            valores=_parsear_carga(campos[5]), **comun)
    if tipo == "H":
        return TramaLatido(seq=_entero(campos[3], "seq", 0, 65535), ts=_entero(campos[4], "ts"),
                           bateria_mv=_entero(campos[5], "bateria_mv"), **comun)
    if tipo == "A":
        if campos[4] not in ("OK", "ERR"):
            raise TramaInvalida(f"estado de ack invalido: {campos[4]!r}")
        return TramaAck(cmd_id=_entero(campos[3], "cmd_id"), estado=campos[4], **comun)
    return TramaComando(cmd_id=_entero(campos[3], "cmd_id"), actuador=campos[4], valor=campos[5], **comun)
