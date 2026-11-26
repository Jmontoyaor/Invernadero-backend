"""Bus de eventos en proceso y WebSocket /ws/live.

Se puede publicar desde cualquier hilo: cada suscriptor recibe el evento en el loop donde se suscribio
(`loop.call_soon_threadsafe`). Los oyentes sincronos (`agregar_oyente`) se llaman en el hilo que publica.
"""
import asyncio
import logging
import threading
from typing import Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

log = logging.getLogger("invernadero.bus")
TAM_COLA = 1000


class BusEventos:
    def __init__(self):
        self._suscriptores: list[tuple[asyncio.Queue, asyncio.AbstractEventLoop]] = []
        self._oyentes: list[Callable[[dict], None]] = []
        self._cerrojo = threading.Lock()

    def suscribir(self) -> asyncio.Queue:
        """Llamar desde una corrutina (usa el loop en ejecucion)."""
        cola: asyncio.Queue = asyncio.Queue(maxsize=TAM_COLA)
        with self._cerrojo:
            self._suscriptores.append((cola, asyncio.get_running_loop()))
        return cola

    def desuscribir(self, cola: asyncio.Queue) -> None:
        with self._cerrojo:
            self._suscriptores = [(q, lp) for q, lp in self._suscriptores if q is not cola]

    def agregar_oyente(self, funcion: Callable[[dict], None]) -> None:
        with self._cerrojo:
            self._oyentes.append(funcion)

    def n_suscriptores(self) -> int:
        return len(self._suscriptores)

    @staticmethod
    def _poner(cola: asyncio.Queue, evento: dict) -> None:
        try:
            cola.put_nowait(evento)
        except asyncio.QueueFull:
            log.warning("cola de suscriptor llena; se descarta un evento")

    def publicar(self, tipo: str, datos: dict) -> None:
        evento = {"type": tipo, "data": datos}
        with self._cerrojo:
            suscriptores = list(self._suscriptores)
            oyentes = list(self._oyentes)
        for cola, loop in suscriptores:
            try:
                loop.call_soon_threadsafe(self._poner, cola, evento)
            except RuntimeError:          # el loop ya se cerro
                self.desuscribir(cola)
        for f in oyentes:
            try:
                f(evento)
            except Exception:
                log.exception("oyente del bus fallo")


router = APIRouter()


@router.websocket("/ws/live")
async def ws_en_vivo(ws: WebSocket):
    from .. import servicios

    bus = servicios.obtener().bus
    await ws.accept()
    cola = bus.suscribir()
    try:
        while True:
            evento = await cola.get()
            await ws.send_json(evento)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.desuscribir(cola)
