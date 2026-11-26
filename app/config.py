"""Configuracion del sistema: variables de entorno con prefijo INVERNADERO_ (y archivo .env)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent


class Ajustes(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INVERNADERO_", env_file=".env", extra="ignore")

    # Base de datos: sqlite por defecto; Postgres con "postgresql+psycopg://usuario:clave@host/bd".
    database_url: str = "sqlite:///./invernadero.db"
    # Transporte: off | sim | auto | ruta del puerto (por ejemplo /dev/ttyACM0).
    serial: str = "off"
    baudios: int = 115200
    # Clave compartida para el HMAC de las tramas.
    key: str = "INVERNADERO_KEY_2026"
    # Semilla del simulador (None = aleatoria) y periodos en segundos.
    sim_semilla: int | None = None
    sim_periodo_lectura_s: float = 2.0
    sim_periodo_latido_s: float = 30.0
    # Despachador de comandos.
    ack_timeout_s: float = 5.0
    ack_intentos: int = 3
    # Estado de enlace: un nodo sin tramas por mas de este tiempo se muestra OFFLINE.
    offline_tras_s: float = 90.0
    log_nivel: str = "INFO"


@lru_cache
def obtener_ajustes() -> Ajustes:
    return Ajustes()
