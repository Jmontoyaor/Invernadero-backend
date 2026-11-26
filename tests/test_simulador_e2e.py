"""Extremo a extremo en proceso: simulador -> procesador -> motor -> despachador -> simulador (ACK)."""
from sqlalchemy import select

from app.comunicacion import protocolo
from app.comunicacion.simulador import SimuladorGateway
from app.db.sesion import sesion
from app.ingesta import procesador
from app.modelos import Comando, Lectura
from tests.conftest import CLAVE


def _correr(svc, reloj, sim, pasos, medio_segundo=0.5):
    for _ in range(pasos):
        reloj.avanzar(medio_segundo)
        sim.paso()
        svc.despachador.tick()


def test_el_ph_sube_se_crea_el_comando_el_nodo_responde_ack_y_el_ph_baja(svc, reloj):
    sim = SimuladorGateway(CLAVE, dispositivos=("NODO-01",), semilla=11, reloj=reloj.ahora, con_fallas=False)
    sim._callback = procesador.procesar_linea           # se avanza a mano con paso(), sin hilo
    svc.transporte = sim

    _correr(svc, reloj, sim, pasos=1200)                # 10 min simulados con la deriva real

    with sesion() as s:
        cmds = list(s.scalars(select(Comando).order_by(Comando.id)))
        ph = [r.value for r in s.scalars(select(Lectura).where(Lectura.sensor == "ph").order_by(Lectura.id))]
    assert cmds, "la regla de pH alto debio crear al menos un comando"
    primero = cmds[0]
    assert (primero.device_id, primero.actuator, primero.origin) == ("NODO-01", "dosificador_acido", "RULE")
    assert primero.status == "CONFIRMED" and primero.attempts == 1 and primero.acked_at is not None

    i = next(k for k, v in enumerate(ph) if v > 6.5)    # lectura que disparo la regla
    assert ph[i + 1] < ph[i] - 0.4                      # el acido bajo el pH ~0.6 (menos la deriva)
    assert max(ph) < 6.8, "el lazo de control debe mantener el pH cerca de la banda"
    assert len(cmds) >= 2, "la regla debe rearmarse y volver a dosificar cuando el pH sube otra vez"


def test_el_gateway_simulado_ignora_comandos_con_hmac_malo_y_responde_err_a_actuadores_desconocidos(svc, reloj):
    recibidas = []
    sim = SimuladorGateway(CLAVE, dispositivos=("NODO-01",), semilla=1, reloj=reloj.ahora, con_fallas=False)
    sim._callback = recibidas.append
    sim.paso()                                          # primera lectura y latido
    recibidas.clear()

    sim.enviar(protocolo.construir_comando("NODO-01", 1, "riego", "ON", "CLAVE_MALA"))
    sim.enviar(protocolo.construir_comando("NODO-01", 2, "helicoptero", "ON", CLAVE))
    reloj.avanzar(1)
    sim.paso()
    acks = [protocolo.parsear(l) for l in recibidas if "|A|" in l]
    assert [(a.cmd_id, a.estado) for a in acks] == [(2, "ERR")]


def test_con_la_misma_semilla_el_simulador_emite_exactamente_las_mismas_lineas(reloj):
    a = SimuladorGateway(CLAVE, semilla=5, reloj=reloj.ahora).generar(40)
    b = SimuladorGateway(CLAVE, semilla=5, reloj=reloj.ahora).generar(40)
    assert a == b and len(a) == 40
    assert any(l.startswith("# ") for l in a) and any("|H|" in l for l in a)
