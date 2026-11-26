from sqlalchemy import select

from app.comunicacion import protocolo
from app.db.sesion import sesion
from app.modelos import Comando
from tests.conftest import CLAVE


def _estado(id_=1):
    with sesion() as s:
        c = s.scalar(select(Comando).where(Comando.id == id_))
        return c.status, c.attempts, c.detail


def test_un_comando_pendiente_se_envia_firmado_y_queda_en_enviado(svc):
    d = svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    assert d["status"] == "PENDING" and d["cmd_id"] == 1
    svc.despachador.tick()
    assert _estado()[:2] == ("SENT", 1)
    assert svc.transporte.enviadas == [protocolo.construir_comando("NODO-01", 1, "riego", "ON", CLAVE)]


def test_un_ack_ok_confirma_el_comando(svc):
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    svc.despachador.tick()
    assert svc.despachador.recibir_ack("NODO-01", 1, "OK") == "CONFIRMED"
    assert _estado()[0] == "CONFIRMED"
    svc.despachador.tick()
    assert len(svc.transporte.enviadas) == 1                   # ya no se reenvia


def test_un_ack_err_deja_el_comando_en_error(svc):
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    svc.despachador.tick()
    assert svc.despachador.recibir_ack("NODO-01", 1, "ERR") == "ERROR"
    assert _estado()[0] == "ERROR"


def test_sin_ack_se_reintenta_tres_veces_y_luego_falla(svc, reloj):
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    svc.despachador.tick()                                     # intento 1
    reloj.avanzar(4.9)
    svc.despachador.tick()
    assert len(svc.transporte.enviadas) == 1                   # aun dentro del timeout de 5 s
    for esperado in (2, 3):
        reloj.avanzar(5)
        svc.despachador.tick()
        assert _estado()[:2] == ("SENT", esperado)
    reloj.avanzar(5)
    svc.despachador.tick()
    estado, intentos, detalle = _estado()
    assert estado == "FAILED" and intentos == 3 and "3 intentos" in detalle
    assert len(svc.transporte.enviadas) == 3


def test_un_ack_tardio_de_un_comando_fallido_o_desconocido_se_ignora(svc, reloj):
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    for _ in range(4):
        svc.despachador.tick()
        reloj.avanzar(5)
    assert _estado()[0] == "FAILED"
    assert svc.despachador.recibir_ack("NODO-01", 1, "OK").startswith("ignorado")
    assert svc.despachador.recibir_ack("NODO-01", 99, "OK").startswith("ignorado")
    assert _estado()[0] == "FAILED"


def test_si_el_transporte_falla_al_enviar_el_intento_cuenta_y_el_timeout_reintenta(svc, reloj):
    def roto(_linea):
        raise OSError("puerto caido")
    svc.despachador.enviar = roto
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    svc.despachador.tick()
    assert _estado()[:2] == ("SENT", 1)
    svc.despachador.enviar = svc.transporte.enviar
    reloj.avanzar(5)
    svc.despachador.tick()
    assert _estado()[:2] == ("SENT", 2) and len(svc.transporte.enviadas) == 1


def test_los_cambios_de_estado_se_publican_en_el_bus(svc):
    eventos = []
    svc.bus.agregar_oyente(eventos.append)
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    svc.despachador.tick()
    svc.despachador.recibir_ack("NODO-01", 1, "OK")
    estados = [e["data"]["status"] for e in eventos if e["type"] == "command"]
    assert estados == ["PENDING", "SENT", "CONFIRMED"]
