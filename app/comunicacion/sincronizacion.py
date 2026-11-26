"""Sincronizacion por dispositivo: duplicados, reinicios/vuelta de SEQ, desorden y desfase de reloj.

Estado en memoria. Al arrancar el backend cada dispositivo se "siembra" con sus ultimas lecturas de
la base (ver `sembrar`) para no confundir un reintento viejo con una sesion nueva.
"""
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from ..tiempo import a_epoch, desde_epoch, utcahora

VENTANA_DUPLICADOS = 64        # N ultimos SEQ recordados por dispositivo
SALTO_REINICIO = 1000          # un SEQ que retrocede mas que esto marca sesion nueva
TOLERANCIA_RELOJ_S = 3600      # |TS - ahora| menor que esto: se confia en el reloj del nodo

NUEVA = "NEW"
DUPLICADA = "DUPLICATE"
FUERA_DE_ORDEN = "OUT_OF_ORDER"


@dataclass
class ResultadoSync:
    estado: str
    boot: int
    ts: datetime                       # hora efectiva
    ts_received: datetime
    ts_device: datetime | None = None
    offset_s: float | None = None

    @property
    def duplicada(self) -> bool:
        return self.estado == DUPLICADA

    @property
    def fuera_de_orden(self) -> bool:
        return self.estado == FUERA_DE_ORDEN


@dataclass
class _Estado:
    boot: int = 0
    ultimo_seq: int | None = None
    recientes: deque = field(default_factory=lambda: deque(maxlen=VENTANA_DUPLICADOS))
    ultimo_visto: datetime | None = None
    offset_s: float | None = None


class Sincronizador:
    def __init__(self, reloj: Callable[[], datetime] = utcahora):
        self._reloj = reloj
        self._estados: dict[str, _Estado] = {}
        self._cerrojo = threading.Lock()

    def reiniciar(self) -> None:
        """Olvida todo el estado en memoria (como tras reiniciar el backend)."""
        with self._cerrojo:
            self._estados.clear()

    def ahora(self) -> datetime:
        return self._reloj()

    def conoce(self, device_id: str) -> bool:
        return device_id in self._estados

    def sembrar(self, device_id: str, historial: list[tuple[int, int]]) -> None:
        """`historial`: pares (boot, seq) de lo ya almacenado, del mas reciente al mas antiguo."""
        with self._cerrojo:
            st = _Estado()
            if historial:
                st.boot, st.ultimo_seq = historial[0]
                for boot, seq in reversed(historial):
                    if boot == st.boot:
                        st.recientes.append(seq)
            self._estados[device_id] = st

    def estado_de(self, device_id: str) -> dict:
        st = self._estados.get(device_id) or _Estado()
        return {"boot": st.boot, "ultimo_seq": st.ultimo_seq, "offset_s": st.offset_s,
                "ultimo_visto": st.ultimo_visto}

    def evaluar(self, device_id: str, seq: int, ts_nodo: int) -> ResultadoSync:
        ahora = self._reloj()
        with self._cerrojo:
            st = self._estados.setdefault(device_id, _Estado())
            if st.ultimo_seq is None:
                estado, st.boot = NUEVA, max(st.boot, 1)
            elif seq in st.recientes and (seq != 0 or st.ultimo_seq == 0):
                estado = DUPLICADA                     # (SEQ 0 tras otro SEQ = reinicio, no reintento)
            elif seq == 0 or st.ultimo_seq - seq > SALTO_REINICIO:
                estado = NUEVA                         # reinicio del nodo o vuelta del contador
                st.boot += 1
                st.recientes.clear()
            elif seq < st.ultimo_seq:
                estado = FUERA_DE_ORDEN
            else:
                estado = NUEVA

            ts_device, offset = None, None
            if ts_nodo > 0 and abs(ts_nodo - a_epoch(ahora)) < TOLERANCIA_RELOJ_S:
                ts_device = desde_epoch(ts_nodo)
                offset = a_epoch(ahora) - ts_nodo

            if estado != DUPLICADA:
                st.recientes.append(seq)
                if estado == NUEVA:
                    st.ultimo_seq = seq
                st.ultimo_visto = ahora
                if offset is not None:
                    st.offset_s = offset
            return ResultadoSync(estado=estado, boot=st.boot, ts=ts_device or ahora,
                                 ts_received=ahora, ts_device=ts_device, offset_s=offset)
