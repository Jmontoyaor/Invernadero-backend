"""Motor y sesiones de SQLAlchemy.

En SQLite una sola conexion se comparte entre hilos (API, serial, despachador), por eso las
sesiones se serializan con un cerrojo. En Postgres no hay cerrojo: el pool maneja la concurrencia.
Regla: no abrir una sesion dentro de otra en el mismo flujo.
"""
import logging
import threading
from contextlib import contextmanager

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from ..config import RAIZ, obtener_ajustes
from ..modelos import Base

log = logging.getLogger("invernadero.db")

_cerrojo = threading.RLock()
_motor: Engine | None = None
_fabrica: sessionmaker | None = None
_es_sqlite = True


def _en_memoria(url) -> bool:
    return url.get_backend_name() == "sqlite" and url.database in (None, "", ":memory:")


def configurar(url: str | None = None) -> Engine:
    """(Re)crea el motor. Sin argumento usa el valor de los ajustes."""
    global _motor, _fabrica, _es_sqlite
    with _cerrojo:
        if _motor is not None:
            _motor.dispose()
        url = url or obtener_ajustes().database_url
        u = make_url(url)
        _es_sqlite = u.get_backend_name() == "sqlite"
        if _es_sqlite:
            kw = {"connect_args": {"check_same_thread": False}}
            if _en_memoria(u):
                kw["poolclass"] = StaticPool
            _motor = create_engine(url, **kw)
        else:
            _motor = create_engine(url, pool_pre_ping=True)
        _fabrica = sessionmaker(bind=_motor, expire_on_commit=False)
        return _motor


def obtener_motor() -> Engine:
    if _motor is None:
        configurar()
    return _motor


def cerrar() -> None:
    global _motor, _fabrica
    with _cerrojo:
        if _motor is not None:
            _motor.dispose()
        _motor, _fabrica = None, None


@contextmanager
def sesion():
    """Sesion con commit al salir (rollback si hay excepcion)."""
    obtener_motor()
    bloqueo = _cerrojo if _es_sqlite else None
    if bloqueo:
        bloqueo.acquire()
    s: Session = _fabrica()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
        if bloqueo:
            bloqueo.release()


def preparar_esquema() -> None:
    """SQLite en memoria: create_all. Cualquier otra base: migraciones de Alembic (upgrade head)."""
    motor = obtener_motor()
    if _en_memoria(motor.url):
        Base.metadata.create_all(motor)
        return
    ejecutar_migraciones(str(motor.url.render_as_string(hide_password=False)))


def ejecutar_migraciones(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "app" / "db" / "migraciones"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["programatico"] = True
    command.upgrade(cfg, "head")


def tablas_existentes() -> set[str]:
    return set(inspect(obtener_motor()).get_table_names())
