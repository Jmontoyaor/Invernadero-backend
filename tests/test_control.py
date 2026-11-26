from sqlalchemy import select

from app.control import reglas
from app.control.reglas import Decision, EstadoDisparo
from app.db.sesion import sesion
from app.modelos import Comando, Umbral


# ---- reglas puras --------------------------------------------------------------------------

def test_un_valor_dentro_de_la_banda_no_decide_nada():
    d, e = reglas.evaluar(5.5, 6.5, 0.1, 6.0, EstadoDisparo())
    assert d == Decision.NINGUNA and e == EstadoDisparo()


def test_cruzar_el_maximo_dispara_alto_una_sola_vez_hasta_rearmar_con_la_histeresis():
    e = EstadoDisparo()
    d, e = reglas.evaluar(5.5, 6.5, 0.1, 6.6, e)
    assert d == Decision.ALTO
    for v in (6.7, 6.55, 6.45):                       # sigue desarmado: 6.45 > 6.5 - 0.1
        d, e = reglas.evaluar(5.5, 6.5, 0.1, v, e)
        assert d == Decision.NINGUNA
    d, e = reglas.evaluar(5.5, 6.5, 0.1, 6.4, e)      # <= max - histeresis: rearmado
    assert d == Decision.NINGUNA and not e.alto
    d, e = reglas.evaluar(5.5, 6.5, 0.1, 6.6, e)
    assert d == Decision.ALTO


def test_el_lado_bajo_funciona_igual_y_es_independiente_del_alto():
    d, e = reglas.evaluar(30, 70, 5, 25, EstadoDisparo())
    assert d == Decision.BAJO
    d, e = reglas.evaluar(30, 70, 5, 33, e)
    assert d == Decision.NINGUNA and e.bajo
    d, e = reglas.evaluar(30, 70, 5, 35, e)
    assert not e.bajo


def test_los_limites_nulos_se_ignoran():
    assert reglas.evaluar(None, 30, 1, 5, EstadoDisparo())[0] == Decision.NINGUNA
    assert reglas.evaluar(10, None, 1, 500, EstadoDisparo())[0] == Decision.NINGUNA


def test_la_accion_se_separa_en_actuador_y_valor():
    assert reglas.separar_accion("dosificador_acido:5") == ("dosificador_acido", "5")
    assert reglas.separar_accion("riego:ON") == ("riego", "ON")
    assert reglas.separar_accion(None) is None and reglas.separar_accion("sin_valor") is None


# ---- motor con base de datos -----------------------------------------------------------------

def _comandos():
    with sesion() as s:
        return list(s.scalars(select(Comando).order_by(Comando.id)))


def test_el_motor_dispara_una_vez_y_se_rearma_con_la_histeresis(svc, reloj):
    motor = svc.motor
    assert len(motor.evaluar("NODO-01", "ph", 6.6)) == 1
    assert motor.evaluar("NODO-01", "ph", 6.7) == []
    assert motor.evaluar("NODO-01", "ph", 6.45) == []
    assert motor.evaluar("NODO-01", "ph", 6.4) == []           # rearmado, sin disparo
    reloj.avanzar(121)                                         # pasa el enfriamiento de 120 s
    assert len(motor.evaluar("NODO-01", "ph", 6.6)) == 1
    cmds = _comandos()
    assert [c.actuator for c in cmds] == ["dosificador_acido", "dosificador_acido"]
    assert cmds[0].value == "5" and cmds[0].origin == "RULE" and cmds[0].status == "PENDING"
    assert [c.cmd_id for c in cmds] == [1, 2]                  # contador por dispositivo


def test_el_enfriamiento_por_dispositivo_y_actuador_suprime_y_luego_permite_reintentar(svc, reloj):
    motor = svc.motor
    motor.evaluar("NODO-01", "ph", 6.6)
    motor.evaluar("NODO-01", "ph", 6.3)                        # rearma
    assert motor.evaluar("NODO-01", "ph", 6.6) == []           # dentro de los 120 s
    assert len(_comandos()) == 1
    # otro dispositivo usa su propio enfriamiento
    assert len(motor.evaluar("NODO-02", "ph", 6.6)) == 1
    reloj.avanzar(121)
    assert len(motor.evaluar("NODO-01", "ph", 6.6)) == 1       # el disparo suprimido no se perdio


def test_un_umbral_propio_del_dispositivo_reemplaza_al_global_del_mismo_sensor(svc):
    with sesion() as s:
        s.add(Umbral(device_id="NODO-01", sensor="ph", min_value=5.0, max_value=6.0, hysteresis=0.1,
                     action_high="dosificador_acido:9", cooldown_s=10))
    creados = svc.motor.evaluar("NODO-01", "ph", 6.2)          # global (6.5) no dispararia
    assert len(creados) == 1 and creados[0]["value"] == "9"
    assert svc.motor.evaluar("NODO-02", "ph", 6.2) == []       # NODO-02 sigue con el global


def test_un_umbral_inactivo_no_dispara(svc):
    with sesion() as s:
        for u in s.scalars(select(Umbral)):
            u.active = False
    assert svc.motor.evaluar("NODO-01", "ph", 9.0) == []
