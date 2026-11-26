"""Despachador de comandos: envia los PENDING por el transporte y espera el ACK del nodo.

Maquina de estados de un comando:
  PENDING -> SENT (intento 1) -> [timeout] SENT (intento 2..N) -> FAILED (se agotaron los intentos)
  SENT -> CONFIRMED (ACK OK) | ERROR (ACK ERR)
`tick()` es sincrono y recibe la hora del reloj inyectado: las pruebas lo llaman a mano. En produccion
un hilo de fondo lo invoca cada `intervalo_s`.
"""
import logging
import threading
from datetime import datetime, timedelta
from typing import Callable

from sqlalchemy import func, select

from ..api.tiempo_real import BusEventos
from ..comunicacion import protocolo
from ..db.sesion import sesion
from ..modelos import Comando
from ..modelos import comando as estados
from ..tiempo import a_iso, utcahora

log = logging.getLogger("invernadero.despachador")


def comando_a_dict(c: Comando) -> dict:
    return {"id": c.id, "cmd_id": c.cmd_id, "device_id": c.device_id, "actuator": c.actuator,
            "value": c.value, "origin": c.origin, "threshold_id": c.threshold_id, "status": c.status,
            "attempts": c.attempts, "created_at": a_iso(c.created_at), "sent_at": a_iso(c.sent_at),
            "acked_at": a_iso(c.acked_at), "detail": c.detail}


class Despachador:
    def __init__(self, clave: str, bus: BusEventos, enviar: Callable[[str], None] | None = None,
                 timeout_s: float = 5.0, max_intentos: int = 3,
                 reloj: Callable[[], datetime] = utcahora, intervalo_s: float = 0.2):
        self.clave = clave
        self.bus = bus
        self.enviar = enviar                 # funcion enviar(linea); None = sin transporte
        self.timeout_s = timeout_s
        self.max_intentos = max_intentos
        self._reloj = reloj
        self._intervalo = intervalo_s
        self._crear = threading.Lock()
        self._despertar = threading.Event()
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    # ---- ciclo de vida -------------------------------------------------
    def iniciar(self) -> None:
        if self._hilo and self._hilo.is_alive():
            return
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, name="despachador", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        self._despertar.set()
        if self._hilo:
            self._hilo.join(timeout=2)
            self._hilo = None

    def _bucle(self) -> None:
        while not self._parar.is_set():
            try:
                self.tick()
            except Exception:
                log.exception("fallo en el ciclo del despachador")
            self._despertar.wait(self._intervalo)
            self._despertar.clear()

    # ---- creacion ------------------------------------------------------
    def crear_comando(self, device_id: str, actuador: str, valor: str, origen: str,
                      umbral_id: int | None = None) -> dict:
        """Crea un comando PENDING con el siguiente cmd_id del dispositivo y despierta al hilo."""
        with self._crear:
            with sesion() as s:
                siguiente = (s.scalar(select(func.max(Comando.cmd_id)).where(Comando.device_id == device_id))
                             or 0) + 1
                c = Comando(cmd_id=siguiente, device_id=device_id, actuator=actuador, value=str(valor),
                            origin=origen, threshold_id=umbral_id, status=estados.PENDIENTE,
                            created_at=self._reloj())
                s.add(c)
                s.flush()
                datos = comando_a_dict(c)
        self.bus.publicar("command", datos)
        self._despertar.set()
        return datos

    # ---- envio y reintentos -------------------------------------------
    def tick(self) -> None:
        ahora = self._reloj()
        limite = ahora - timedelta(seconds=self.timeout_s)
        cambios: list[dict] = []
        a_enviar: list[tuple[int, str]] = []        # (id, linea)
        with sesion() as s:
            filas = s.scalars(select(Comando).where(Comando.status.in_((estados.PENDIENTE, estados.ENVIADO)))
                              .order_by(Comando.id)).all()
            for c in filas:
                if c.status == estados.ENVIADO and c.sent_at > limite:
                    continue                         # sigue esperando el ACK
                if c.status == estados.ENVIADO and c.attempts >= self.max_intentos:
                    c.status = estados.FALLIDO
                    c.detail = f"sin ACK tras {c.attempts} intentos"
                    cambios.append(comando_a_dict(c))
                    continue
                c.attempts += 1
                c.status = estados.ENVIADO
                c.sent_at = ahora
                a_enviar.append((c.id, protocolo.construir_comando(c.device_id, c.cmd_id, c.actuator,
                                                                   c.value, self.clave)))
                cambios.append(comando_a_dict(c))
        # El envio va fuera de la sesion: el transporte puede responder desde otro hilo.
        for _, linea in a_enviar:
            self._transmitir(linea)
        for datos in cambios:
            self.bus.publicar("command", datos)

    def _transmitir(self, linea: str) -> None:
        if self.enviar is None:
            log.warning("sin transporte: no se pudo enviar %s", linea)
            return
        try:
            self.enviar(linea)
        except Exception as e:                       # el intento cuenta; el timeout reintentara
            log.warning("envio fallido (%s): %s", linea, e)

    # ---- ACK -----------------------------------------------------------
    def recibir_ack(self, device_id: str, cmd_id: int, estado: str) -> str:
        """Aplica el ACK de un nodo. Devuelve el estado final o un texto con el motivo si se ignora."""
        with sesion() as s:
            c = s.scalar(select(Comando).where(Comando.device_id == device_id, Comando.cmd_id == cmd_id))
            if c is None:
                return "ignorado: comando desconocido"
            if c.status != estados.ENVIADO:
                return f"ignorado: comando en estado {c.status}"
            c.status = estados.CONFIRMADO if estado == "OK" else estados.ERROR
            c.acked_at = self._reloj()
            if estado != "OK":
                c.detail = "el nodo respondio ERR"
            datos = comando_a_dict(c)
        self.bus.publicar("command", datos)
        return datos["status"]
