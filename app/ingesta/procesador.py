"""Punto unico de ingreso de lineas: `procesar_linea`.

Orden: parsear -> dispositivo registrado y activo -> HMAC -> sincronizacion -> validar -> guardar
-> actualizar dispositivo -> control (solo si es nueva y en orden) -> evento en tiempo real.
Las lineas ACK se enrutan al despachador.
"""
import logging
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .. import servicios as _servicios
from ..comunicacion import protocolo
from ..comunicacion.protocolo import TramaAck, TramaComando, TramaInvalida, TramaLatido, TramaLectura
from ..comunicacion.sincronizacion import DUPLICADA
from ..db.sesion import sesion
from ..modelos import Dispositivo, Lectura
from ..tiempo import a_iso
from . import validador

log = logging.getLogger("invernadero.ingesta")

DESCARTADA = "DISCARDED"
RECHAZADA = "REJECTED"
LATIDO = "HEARTBEAT"
DUPLICADO = "DUPLICATE"
ACEPTADA = "ACCEPTED"
ACK = "ACK"


@dataclass
class Resultado:
    estado: str
    device_id: str | None = None
    motivo: str | None = None
    lecturas: int = 0
    fuera_de_orden: bool = False
    descartados: list = field(default_factory=list)
    comandos: list = field(default_factory=list)

    def a_dict(self) -> dict:
        return {"status": self.estado, "device_id": self.device_id, "reason": self.motivo,
                "readings": self.lecturas, "out_of_order": self.fuera_de_orden,
                "dropped": [{"sensor": s, "reason": m} for s, m in self.descartados],
                "commands": [c["id"] for c in self.comandos]}


def _rechazo(motivo, device_id=None) -> Resultado:
    log.warning("rechazada %s: %s", device_id or "?", motivo)
    return Resultado(RECHAZADA, device_id, motivo)


def _semilla(s, device_id: str) -> list[tuple[int, int]]:
    # Ultimas parejas (boot, seq) distintas, la mas reciente primero.
    ids = s.execute(select(Lectura.boot, Lectura.seq, Lectura.id).where(Lectura.device_id == device_id)
                    .order_by(Lectura.id.desc()).limit(500)).all()
    vistos, historial = set(), []
    for boot, seq, _ in ids:
        if (boot, seq) not in vistos:
            vistos.add((boot, seq))
            historial.append((boot, seq))
        if len(historial) >= 64:
            break
    return historial


def procesar_linea(linea: str, sintetico: bool = False) -> Resultado:
    svc = _servicios.obtener()
    try:
        trama = protocolo.parsear(linea)
    except TramaInvalida as e:
        return _rechazo(str(e))
    if trama is None:
        return Resultado(DESCARTADA)
    if isinstance(trama, TramaComando):
        return Resultado(DESCARTADA, trama.device_id, "eco de un comando de bajada")

    with sesion() as s:
        disp = s.get(Dispositivo, trama.device_id)
        if disp is None:
            return _rechazo("dispositivo no registrado", trama.device_id)
        if not disp.active:
            return _rechazo("dispositivo inactivo", trama.device_id)
        if not protocolo.verificar_hmac(trama, svc.ajustes.key):
            return _rechazo("HMAC invalido", trama.device_id)
        if isinstance(trama, TramaLectura) and not svc.sync.conoce(trama.device_id):
            svc.sync.sembrar(trama.device_id, _semilla(s, trama.device_id))

        if isinstance(trama, TramaAck):
            disp.last_seen = svc.sync.ahora()
            if trama.rssi is not None:
                disp.rssi = trama.rssi
            datos_disp = _dispositivo_a_dict(disp)
            salida = ("ack", trama)
        elif isinstance(trama, TramaLatido):
            disp.last_seen = svc.sync.ahora()
            disp.battery_mv = trama.bateria_mv
            if trama.rssi is not None:
                disp.rssi = trama.rssi
            datos_disp = _dispositivo_a_dict(disp)
            salida = ("latido", None)
        else:
            sync = svc.sync.evaluar(trama.device_id, trama.seq, trama.ts)
            if sync.estado == DUPLICADA:
                return Resultado(DUPLICADO, trama.device_id, f"seq {trama.seq} ya recibido")
            val = validador.validar(trama.valores)
            if val.rechazada:
                return _rechazo(val.motivo() or "sin campos validos", trama.device_id)
            nuevas = [Lectura(device_id=trama.device_id, seq=trama.seq, boot=sync.boot, ts=sync.ts,
                              ts_device=sync.ts_device, ts_received=sync.ts_received, offset_s=sync.offset_s,
                              sensor=k, value=v, unit=validador.unidad_de(k),
                              out_of_order=sync.fuera_de_orden, is_synthetic=sintetico)
                      for k, v in val.validos.items()]
            try:
                s.add_all(nuevas)
                s.flush()
            except IntegrityError:
                s.rollback()
                return Resultado(DUPLICADO, trama.device_id, "ya existe (device, seq, boot)")
            disp = s.get(Dispositivo, trama.device_id)
            disp.last_seen = sync.ts_received
            if trama.rssi is not None:
                disp.rssi = trama.rssi
            datos_disp = _dispositivo_a_dict(disp)
            salida = ("lectura", (sync, val, nuevas))
            evento_lectura = {"device_id": trama.device_id, "seq": trama.seq, "boot": sync.boot,
                              "ts": a_iso(sync.ts), "out_of_order": sync.fuera_de_orden,
                              "is_synthetic": sintetico,
                              "readings": [{"sensor": r.sensor, "value": r.value, "unit": r.unit}
                                           for r in nuevas]}

    # ---- fuera de la sesion: ACK, control y eventos ----
    tipo, extra = salida
    if tipo == "ack":
        estado_final = svc.despachador.recibir_ack(trama.device_id, extra.cmd_id, extra.estado)
        svc.bus.publicar("device", datos_disp)
        return Resultado(ACK, trama.device_id, f"cmd {extra.cmd_id} {extra.estado}: {estado_final}")
    if tipo == "latido":
        svc.bus.publicar("device", datos_disp)
        return Resultado(LATIDO, trama.device_id)

    sync, val, nuevas = extra
    comandos = []
    if not sync.fuera_de_orden:                  # un dato viejo nunca actua
        for r in nuevas:
            comandos += svc.motor.evaluar(r.device_id, r.sensor, r.value)
    svc.bus.publicar("reading", evento_lectura)
    svc.bus.publicar("device", datos_disp)
    return Resultado(ACEPTADA, trama.device_id, val.motivo() or None, len(nuevas),
                     sync.fuera_de_orden, val.descartados, comandos)


def _dispositivo_a_dict(d: Dispositivo) -> dict:
    return {"id": d.id, "name": d.name, "zone": d.zone, "active": d.active, "last_seen": a_iso(d.last_seen),
            "battery_mv": d.battery_mv, "rssi": d.rssi, "link": "ONLINE"}
