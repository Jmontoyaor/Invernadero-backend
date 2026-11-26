"""Gateway simulado dentro del proceso (sin hardware). Misma interfaz que `serial_lector`.

Emite tramas firmadas de los nodos sembrados, latidos, algun reintento duplicado y alguna trama con
HMAC malo. Responde a los comandos `V1|C` con `V1|A|...|OK` tras un retardo y aplica su efecto a un
modelo fisico sencillo (el pH deriva hacia arriba hasta que una regla dosifica acido).

Es determinista con `semilla`. `paso()` avanza el modelo segun el reloj inyectado: el hilo de fondo
lo llama cada 0.1 s y las pruebas lo llaman a mano con un reloj falso.

CLI:  python -m app.comunicacion.simulador --imprimir --n 20 [--semilla 7]
"""
import argparse
import logging
import random
import threading
from datetime import datetime, timedelta
from typing import Callable

from ..tiempo import a_epoch, utcahora
from . import protocolo

log = logging.getLogger("invernadero.simulador")

DISPOSITIVOS_BASE = ("NODO-01", "NODO-02", "NODO-03")
PH_INICIAL = {"NODO-01": 6.35, "NODO-02": 6.2, "NODO-03": 6.0}
SIN_RELOJ = ("NODO-03",)         # este nodo no tiene RTC: manda TS=0
CLAVE_INCORRECTA = "CLAVE_QUE_NO_ES"


class SimuladorGateway:
    def __init__(self, clave: str, dispositivos=DISPOSITIVOS_BASE, semilla: int | None = None,
                 reloj: Callable[[], datetime] = utcahora, periodo_lectura_s: float = 2.0,
                 periodo_latido_s: float = 30.0, retardo_ack_s: float = 0.5, deriva_ph: float = 0.004,
                 con_fallas: bool = True):
        self.clave = clave
        self._reloj = reloj
        self._rng = random.Random(semilla)
        self._p_lectura = timedelta(seconds=periodo_lectura_s)
        self._p_latido = timedelta(seconds=periodo_latido_s)
        self._retardo_ack = timedelta(seconds=retardo_ack_s)
        self._deriva_ph = deriva_ph
        self._con_fallas = con_fallas
        self._callback: Callable[[str], None] | None = None
        self._cerrojo = threading.RLock()
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._prox_lectura: datetime | None = None
        self._prox_latido: datetime | None = None
        self._acks: list[tuple[datetime, str, int, str, str]] = []   # (cuando, dev, cmd, actuador, valor)
        self._nodos = {d: {"seq": 0, "ph": PH_INICIAL.get(d, 6.1), "temp": 24.0, "hum": 70.0, "suelo": 55.0,
                           "ec": 1.8, "luz": 12000.0, "co2": 650.0, "bateria": 3900}
                       for d in dispositivos}

    # ---- interfaz comun de transporte ---------------------------------
    def iniciar(self, callback_linea: Callable[[str], None]) -> None:
        self._callback = callback_linea
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, name="simulador", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=2)
            self._hilo = None

    def enviar(self, linea: str) -> None:
        """Recibe un comando de bajada; programa su ACK."""
        try:
            trama = protocolo.parsear(linea)
        except protocolo.TramaInvalida:
            return
        if not isinstance(trama, protocolo.TramaComando) or not protocolo.verificar_hmac(trama, self.clave):
            log.warning("comando ignorado por el gateway simulado: %s", linea)
            return
        with self._cerrojo:
            if trama.device_id in self._nodos:
                self._acks.append((self._reloj() + self._retardo_ack, trama.device_id, trama.cmd_id,
                                   trama.actuador, trama.valor))

    # ---- modelo --------------------------------------------------------
    def _bucle(self) -> None:
        while not self._parar.is_set():
            try:
                self.paso()
            except Exception:
                log.exception("fallo en el simulador")
            self._parar.wait(0.1)

    def paso(self) -> list[str]:
        """Genera lo que corresponda a la hora actual del reloj. Devuelve las lineas emitidas."""
        lineas: list[str] = []
        with self._cerrojo:
            ahora = self._reloj()
            if self._prox_lectura is None:
                self._prox_lectura = self._prox_latido = ahora
            pendientes = sorted(a for a in self._acks if a[0] <= ahora)
            self._acks = [a for a in self._acks if a[0] > ahora]
            for _, dev, cmd, actuador, valor in pendientes:
                lineas.append(self._responder(dev, cmd, actuador, valor))
            if ahora >= self._prox_lectura:
                self._prox_lectura = ahora + self._p_lectura
                for dev in self._nodos:
                    lineas += self._lecturas(dev, ahora)
            if ahora >= self._prox_latido:
                self._prox_latido = ahora + self._p_latido
                lineas.append("# gateway simulado: ok")
                for dev in self._nodos:
                    lineas.append(self._latido(dev, ahora))
        if self._callback:
            for linea in lineas:
                try:
                    self._callback(linea)
                except Exception:
                    log.exception("el consumidor fallo con %s", linea)
        return lineas

    def generar(self, n: int) -> list[str]:
        """Genera `n` lineas avanzando un reloj virtual (para --imprimir y pruebas)."""
        virtual = [self._reloj()]
        self._reloj = lambda: virtual[0]
        self._callback = None
        salida: list[str] = []
        while len(salida) < n:
            salida += self.paso()
            virtual[0] += timedelta(seconds=self._p_lectura.total_seconds() / 2 or 1)
        return salida[:n]

    def _siguiente_seq(self, nodo: dict) -> int:
        nodo["seq"] = (nodo["seq"] + 1) % 65536
        return nodo["seq"]

    def _ts(self, dev: str, ahora: datetime) -> int:
        return 0 if dev in SIN_RELOJ else int(a_epoch(ahora))

    def _rssi(self) -> int | None:
        return self._rng.randint(-95, -55) if self._rng.random() < 0.9 else None

    def _lecturas(self, dev: str, ahora: datetime) -> list[str]:
        n, r = self._nodos[dev], self._rng
        n["ph"] += self._deriva_ph + r.uniform(-0.01, 0.01)
        n["temp"] += r.uniform(-0.2, 0.2) + (24.0 - n["temp"]) * 0.05
        n["hum"] += r.uniform(-0.5, 0.5) + (70.0 - n["hum"]) * 0.05
        n["suelo"] -= 0.1 + r.uniform(0, 0.05)
        valores = {"temp": round(n["temp"], 1), "hum": round(n["hum"], 1), "ph": round(n["ph"], 2),
                   "ec": round(1.8 + r.uniform(-0.1, 0.1), 2), "luz": round(12000 + r.uniform(-800, 800)),
                   "co2": round(650 + r.uniform(-40, 40)), "suelo": round(n["suelo"], 1)}
        seq = self._siguiente_seq(n)
        linea = protocolo.construir_lectura(dev, seq, self._ts(dev, ahora), valores, self.clave, self._rssi())
        lineas = [linea]
        if self._con_fallas:
            if r.random() < 0.06:                       # reintento de la misma trama (duplicado)
                lineas.append(linea)
            if r.random() < 0.04:                       # trama corrupta: HMAC de otra clave
                lineas.append(protocolo.construir_lectura(
                    dev, (seq + 1) % 65536, self._ts(dev, ahora), valores, CLAVE_INCORRECTA, self._rssi()))
        return lineas

    def _latido(self, dev: str, ahora: datetime) -> str:
        n = self._nodos[dev]
        n["bateria"] = max(3300, n["bateria"] - self._rng.randint(0, 3))
        return protocolo.construir_latido(dev, self._siguiente_seq(n), self._ts(dev, ahora), n["bateria"],
                                          self.clave, self._rssi())

    def _responder(self, dev: str, cmd: int, actuador: str, valor: str) -> str:
        """Aplica el efecto del comando y devuelve la linea de ACK."""
        n = self._nodos[dev]
        try:
            if actuador in ("dosificador_acido", "dosificador_base"):
                dosis = float(valor)
                signo = -1 if actuador == "dosificador_acido" else 1
                n["ph"] += signo * 0.6 * dosis / 5
            elif actuador == "riego" and valor.upper() == "ON":
                n["suelo"] = min(100.0, n["suelo"] + 15)
            elif actuador == "ventilador" and valor.upper() == "ON":
                n["temp"] -= 2.0
                n["hum"] -= 5.0
            elif actuador == "calefactor" and valor.upper() == "ON":
                n["temp"] += 2.0
            elif actuador == "nebulizador" and valor.upper() == "ON":
                n["hum"] = min(100.0, n["hum"] + 8.0)
            elif actuador in ("riego", "ventilador", "calefactor", "nebulizador") and valor.upper() == "OFF":
                pass
            else:
                raise ValueError(f"actuador o valor no soportado: {actuador}:{valor}")
            estado = "OK"
        except ValueError as e:
            log.info("comando rechazado por el nodo simulado %s: %s", dev, e)
            estado = "ERR"
        return protocolo.construir_ack(dev, cmd, estado, self.clave, self._rssi())


def main(argv=None):
    ap = argparse.ArgumentParser(description="Gateway simulado: imprime tramas de ejemplo")
    ap.add_argument("--imprimir", action="store_true", help="imprimir las lineas en vez de arrancar un hilo")
    ap.add_argument("--n", type=int, default=20, help="cantidad de lineas")
    ap.add_argument("--semilla", type=int, default=None)
    ap.add_argument("--clave", default=None, help="clave HMAC (por defecto la de los ajustes)")
    args = ap.parse_args(argv)
    from ..config import obtener_ajustes
    clave = args.clave or obtener_ajustes().key
    if not args.imprimir:
        ap.error("usa --imprimir (el simulador en vivo lo arranca la API con INVERNADERO_SERIAL=sim)")
    sim = SimuladorGateway(clave, semilla=args.semilla)
    for linea in sim.generar(args.n):
        print(linea)


if __name__ == "__main__":
    main()
