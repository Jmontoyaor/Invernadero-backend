"""Aplicacion FastAPI.

Arranque con el gateway simulado:   INVERNADERO_SERIAL=sim uv run uvicorn app.main:app --port 8000
Con el gateway real (ST-LINK):      INVERNADERO_SERIAL=auto uv run uvicorn app.main:app --port 8000
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import servicios
from .api import comandos, dispositivos, lecturas, reportes, salud, tiempo_real, umbrales
from .comunicacion.fabrica import crear_transporte
from .config import RAIZ
from .db import semilla, sesion
from .ingesta import procesador

log = logging.getLogger("invernadero")


@asynccontextmanager
async def _vida(app: FastAPI):
    svc = servicios.obtener()
    logging.basicConfig(level=svc.ajustes.log_nivel.upper(), format="%(asctime)s %(name)s %(message)s",
                        datefmt="%H:%M:%S")
    sesion.preparar_esquema()
    if semilla.sembrar():
        log.info("base de datos sembrada con los dispositivos y umbrales por defecto")
    svc.despachador.iniciar()
    svc.transporte = crear_transporte(svc.ajustes)
    if svc.transporte is not None:
        svc.transporte.iniciar(procesador.procesar_linea)
        log.info("transporte '%s' iniciado", svc.ajustes.serial)
    else:
        log.info("transporte apagado (INVERNADERO_SERIAL=off): solo entrada por POST /api/readings/raw")
    yield
    if svc.transporte is not None:
        svc.transporte.detener()
        svc.transporte = None
    svc.despachador.detener()


def crear_app() -> FastAPI:
    app = FastAPI(title="Invernadero", version="0.1.0", lifespan=_vida)
    for modulo in (salud, dispositivos, lecturas, umbrales, comandos, reportes, tiempo_real):
        app.include_router(modulo.router)
    indice = RAIZ / "frontend" / "index.html"
    if indice.exists():   # al final: las rutas /api y /ws tienen prioridad sobre los archivos estaticos
        app.mount("/", StaticFiles(directory=indice.parent, html=True), name="tablero")
    return app


app = crear_app()
