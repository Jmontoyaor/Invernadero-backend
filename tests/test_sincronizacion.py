import pytest

from app.comunicacion import sincronizacion as sync
from app.tiempo import a_epoch, utcahora
from tests.conftest import RelojFalso


@pytest.fixture
def reloj():
    return RelojFalso()


@pytest.fixture
def s(reloj):
    return sync.Sincronizador(reloj.ahora)


def test_un_seq_repetido_dentro_de_la_ventana_es_duplicado(s):
    assert s.evaluar("N", 5, 0).estado == sync.NUEVA
    assert s.evaluar("N", 6, 0).estado == sync.NUEVA
    assert s.evaluar("N", 5, 0).estado == sync.DUPLICADA
    assert s.evaluar("N", 6, 0).duplicada


def test_un_seq_menor_dentro_de_la_ventana_y_no_visto_es_fuera_de_orden(s):
    s.evaluar("N", 10, 0)
    s.evaluar("N", 13, 0)
    r = s.evaluar("N", 11, 0)
    assert r.fuera_de_orden and r.boot == 1
    assert s.evaluar("N", 14, 0).estado == sync.NUEVA          # el ultimo seq sigue siendo 13


def test_un_seq_que_retrocede_mucho_o_vale_cero_cuenta_como_reinicio_y_sube_boot(s):
    s.evaluar("N", 5000, 0)
    r = s.evaluar("N", 3, 0)                                    # retrocede mas de 1000
    assert r.estado == sync.NUEVA and r.boot == 2
    assert s.evaluar("N", 4, 0).boot == 2
    assert s.evaluar("N", 0, 0).boot == 3                       # SEQ 0 = sesion nueva
    assert s.evaluar("N", 3, 0).estado == sync.NUEVA            # el 3 de la sesion anterior ya no cuenta


def test_la_vuelta_del_contador_en_65535_a_0_crea_una_sesion_nueva(s):
    s.evaluar("N", 65535, 0)
    assert s.evaluar("N", 0, 0).boot == 2


def test_los_dispositivos_no_comparten_estado(s):
    s.evaluar("A", 1, 0)
    assert s.evaluar("B", 1, 0).estado == sync.NUEVA


def test_el_reloj_del_nodo_cercano_al_servidor_se_usa_y_calcula_el_desfase(s, reloj):
    ts_nodo = int(a_epoch(reloj.ahora())) - 120
    r = s.evaluar("N", 1, ts_nodo)
    assert r.ts_device is not None and r.ts == r.ts_device
    assert r.offset_s == pytest.approx(120, abs=1)
    assert r.ts_received == reloj.ahora()
    assert s.estado_de("N")["offset_s"] == pytest.approx(120, abs=1)


def test_un_ts_cero_o_muy_desfasado_se_ignora_y_la_hora_efectiva_es_la_de_recepcion(s, reloj):
    sin_rtc = s.evaluar("N", 1, 0)
    assert sin_rtc.ts_device is None and sin_rtc.offset_s is None and sin_rtc.ts == reloj.ahora()
    lejano = s.evaluar("N", 2, int(a_epoch(reloj.ahora())) - 7200)
    assert lejano.ts_device is None and lejano.ts == reloj.ahora()


def test_sembrar_con_el_historial_evita_tomar_un_reintento_viejo_como_dato_nuevo(s):
    s.sembrar("N", [(2, 40), (2, 39), (2, 38)])
    assert s.evaluar("N", 39, 0).duplicada
    r = s.evaluar("N", 41, 0)
    assert r.estado == sync.NUEVA and r.boot == 2
