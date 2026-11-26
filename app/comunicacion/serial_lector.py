"""Transporte serie: lee las tramas del gateway STM32 y escribe los comandos de bajada.

Interfaz comun con el simulador: `iniciar(callback_linea)`, `enviar(linea)`, `detener()`.
Un hilo demonio lee el puerto; si el USB se cae reintenta cada 2 s. Solo un programa puede abrir
el puerto: cierra antes cualquier monitor serie.

CLI (sin hardware, util para repetir capturas):
    python -m app.comunicacion.serial_lector --archivo captura.txt     # o '-' para stdin
    python -m app.comunicacion.serial_lector --puerto /dev/ttyACM0     # lee el puerto en vivo
"""
import argparse
import glob
import logging
import sys
import threading
from typing import Callable

log = logging.getLogger("invernadero.serial")
ESPERA_REINTENTO_S = 2.0


def encontrar_puerto() -> str | None:
    """Ruta del ST-LINK (Linux: /dev/serial/by-id/*STLink*if02), luego ttyACM*/ttyUSB*, o None."""
    for patron in ("/dev/serial/by-id/*STLink*if02", "/dev/serial/by-id/*STLink*"):
        puertos = sorted(glob.glob(patron))
        if puertos:
            return puertos[0]
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            if "stlink" in ((p.description or "") + (p.product or "")).lower():
                return p.device
    except ImportError:
        pass
    for patron in ("/dev/ttyACM*", "/dev/ttyUSB*"):
        puertos = sorted(glob.glob(patron))
        if puertos:
            return puertos[0]
    return None


class LectorSerial:
    def __init__(self, puerto: str = "auto", baudios: int = 115200):
        self.puerto = puerto
        self.baudios = baudios
        self._ser = None
        self._escritura = threading.Lock()
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def iniciar(self, callback_linea: Callable[[str], None]) -> None:
        self._parar.clear()
        self._hilo = threading.Thread(target=self._bucle, args=(callback_linea,),
                                      name="lector-serial", daemon=True)
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        if self._hilo:
            self._hilo.join(timeout=3)
            self._hilo = None

    def enviar(self, linea: str) -> None:
        from ..servicios import TransporteNoDisponible
        with self._escritura:
            if self._ser is None:
                raise TransporteNoDisponible("puerto serie no conectado")
            datos = (linea.rstrip("\r\n") + "\n").encode("ascii")
            self._ser.write(datos)
            self._ser.flush()

    def _bucle(self, callback: Callable[[str], None]) -> None:
        import serial
        while not self._parar.is_set():
            ruta = self.puerto if self.puerto != "auto" else encontrar_puerto()
            if not ruta:
                log.warning("no encuentro el puerto; reintento en %.0f s", ESPERA_REINTENTO_S)
                self._parar.wait(ESPERA_REINTENTO_S)
                continue
            try:
                with serial.Serial(ruta, self.baudios, timeout=1) as ser:
                    with self._escritura:
                        self._ser = ser
                    log.info("escuchando %s a %d baudios", ruta, self.baudios)
                    while not self._parar.is_set():
                        crudo = ser.readline()
                        if crudo:
                            try:
                                callback(crudo.decode("ascii", errors="ignore"))
                            except Exception:
                                log.exception("fallo al procesar la linea")
            except (serial.SerialException, OSError) as e:
                log.warning("puerto %s: %s; reintento en %.0f s", ruta, e, ESPERA_REINTENTO_S)
                self._parar.wait(ESPERA_REINTENTO_S)
            finally:
                with self._escritura:
                    self._ser = None


def main(argv=None):
    ap = argparse.ArgumentParser(description="Lector serie del gateway -> procesar_linea")
    ap.add_argument("--puerto", default="auto", help="ruta del puerto (por defecto autodetecta)")
    ap.add_argument("--archivo", help="leer de un archivo (o '-' para stdin) en vez del puerto")
    ap.add_argument("--sintetico", action="store_true", help="marcar las lecturas como sinteticas")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    from ..db import semilla, sesion
    from ..ingesta import procesador

    sesion.preparar_esquema()
    semilla.sembrar()
    contadores: dict[str, int] = {}

    def procesar(linea: str) -> None:
        res = procesador.procesar_linea(linea, sintetico=args.sintetico)
        contadores[res.estado] = contadores.get(res.estado, 0) + 1
        if res.estado != procesador.DESCARTADA:
            log.info("%s %s%s", res.estado, res.device_id or "", f" - {res.motivo}" if res.motivo else "")

    if args.archivo:
        fuente = sys.stdin if args.archivo == "-" else open(args.archivo, encoding="utf-8", errors="ignore")
        for linea in fuente:
            procesar(linea)
        print("resumen:", dict(sorted(contadores.items())))
        return
    lector = LectorSerial(args.puerto)
    lector.iniciar(procesar)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        lector.detener()
        print("\nresumen:", dict(sorted(contadores.items())))


if __name__ == "__main__":
    main()
