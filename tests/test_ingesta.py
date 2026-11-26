from sqlalchemy import select

from app.comunicacion import protocolo
from app.db.sesion import sesion
from app.ingesta import procesador as p
from app.modelos import Comando, Dispositivo, Lectura
from app.tiempo import a_epoch
from tests.conftest import CLAVE, VALORES_OK, lectura


def _lecturas(**filtro):
    with sesion() as s:
        return list(s.scalars(select(Lectura).filter_by(**filtro).order_by(Lectura.id)))


def _disp(id_="NODO-01"):
    with sesion() as s:
        return s.get(Dispositivo, id_)


def test_las_lineas_de_diagnostico_y_vacias_se_descartan(svc):
    assert p.procesar_linea("# gateway ok").estado == p.DESCARTADA
    assert p.procesar_linea("").estado == p.DESCARTADA


def test_una_lectura_valida_se_guarda_por_sensor_y_actualiza_el_dispositivo(svc):
    r = p.procesar_linea(lectura(VALORES_OK, seq=1, rssi=-80))
    assert r.estado == p.ACEPTADA and r.lecturas == 7 and not r.fuera_de_orden
    filas = _lecturas(device_id="NODO-01")
    assert {f.sensor for f in filas} == set(VALORES_OK)
    assert all(f.seq == 1 and f.boot == 1 and not f.is_synthetic for f in filas)
    d = _disp()
    assert d.rssi == -80 and d.last_seen is not None


def test_una_trama_sintetica_marca_las_filas(svc):
    p.procesar_linea(lectura({"temp": 20}), sintetico=True)
    assert _lecturas()[0].is_synthetic is True


def test_un_dispositivo_no_registrado_o_inactivo_se_rechaza_antes_de_guardar(svc):
    r = p.procesar_linea(lectura({"temp": 20}, dev="NODO-99"))
    assert r.estado == p.RECHAZADA and "no registrado" in r.motivo
    with sesion() as s:
        s.get(Dispositivo, "NODO-02").active = False
    r = p.procesar_linea(lectura({"temp": 20}, dev="NODO-02"))
    assert r.estado == p.RECHAZADA and "inactivo" in r.motivo
    assert _lecturas() == []


def test_un_hmac_invalido_se_rechaza_y_no_toca_el_dispositivo(svc):
    r = p.procesar_linea(lectura({"temp": 20}, clave="OTRA"))
    assert r.estado == p.RECHAZADA and "HMAC" in r.motivo
    assert _lecturas() == [] and _disp().last_seen is None


def test_una_version_desconocida_se_rechaza(svc):
    r = p.procesar_linea(lectura({"temp": 20}).replace("V1|", "V9|", 1))
    assert r.estado == p.RECHAZADA and "version" in r.motivo


def test_el_mismo_seq_dos_veces_es_duplicado_y_no_duplica_filas(svc):
    linea = lectura({"temp": 20, "hum": 50}, seq=7)
    assert p.procesar_linea(linea).estado == p.ACEPTADA
    assert p.procesar_linea(linea).estado == p.DUPLICADO
    assert len(_lecturas()) == 2


def test_tras_reiniciar_el_backend_un_reintento_ya_guardado_sigue_siendo_duplicado(svc):
    linea = lectura({"temp": 20}, seq=7)
    p.procesar_linea(linea)
    svc.sync.reiniciar()                            # estado en memoria vacio, como tras un reinicio
    assert p.procesar_linea(linea).estado == p.DUPLICADO
    assert len(_lecturas()) == 1


def test_una_lectura_fuera_de_orden_se_guarda_marcada_y_no_activa_el_control(svc):
    p.procesar_linea(lectura({"ph": 6.0}, seq=10))
    p.procesar_linea(lectura({"ph": 6.0}, seq=12))
    r = p.procesar_linea(lectura({"ph": 9.9}, seq=11))      # llega tarde y con pH alto
    assert r.estado == p.ACEPTADA and r.fuera_de_orden and r.comandos == []
    assert [f.out_of_order for f in _lecturas(sensor="ph")] == [False, False, True]
    with sesion() as s:
        assert s.scalar(select(Comando)) is None


def test_una_lectura_en_orden_fuera_de_umbral_crea_un_comando_de_regla(svc):
    r = p.procesar_linea(lectura({"ph": 6.9}, seq=1))
    assert r.estado == p.ACEPTADA and len(r.comandos) == 1
    with sesion() as s:
        c = s.scalar(select(Comando))
        assert (c.actuator, c.value, c.origin, c.device_id) == ("dosificador_acido", "5", "RULE", "NODO-01")


def test_los_campos_invalidos_se_descartan_y_el_resto_se_guarda(svc):
    r = p.procesar_linea(lectura({"temp": 22.0, "ph": 99.0, "viento": 3.0}, seq=1))
    assert r.estado == p.ACEPTADA and r.lecturas == 1
    assert {s for s, _ in r.descartados} == {"ph", "viento"}
    assert [f.sensor for f in _lecturas()] == ["temp"]


def test_si_ningun_campo_es_valido_la_lectura_se_rechaza(svc):
    r = p.procesar_linea(lectura({"ph": 99.0}, seq=1))
    assert r.estado == p.RECHAZADA and _lecturas() == []


def test_el_reloj_del_nodo_se_usa_cuando_es_cercano_y_se_guarda_el_desfase(svc, reloj):
    ts = int(a_epoch(reloj.ahora())) - 30
    p.procesar_linea(lectura({"temp": 20}, seq=1, ts=ts))
    f = _lecturas()[0]
    assert f.ts_device is not None and f.ts == f.ts_device and f.offset_s == 30
    assert f.ts_received == reloj.ahora()


def test_un_latido_actualiza_bateria_rssi_y_ultima_vez_visto(svc):
    r = p.procesar_linea(protocolo.construir_latido("NODO-03", 5, 0, 3712, CLAVE, -91))
    assert r.estado == p.LATIDO
    d = _disp("NODO-03")
    assert (d.battery_mv, d.rssi) == (3712, -91) and d.last_seen is not None


def test_un_ack_se_enruta_al_despachador_y_confirma_el_comando(svc):
    svc.despachador.crear_comando("NODO-01", "riego", "ON", "MANUAL")
    svc.despachador.tick()
    r = p.procesar_linea(protocolo.construir_ack("NODO-01", 1, "OK", CLAVE))
    assert r.estado == p.ACK
    with sesion() as s:
        assert s.scalar(select(Comando)).status == "CONFIRMED"


def test_los_eventos_de_lectura_y_dispositivo_se_publican_en_el_bus(svc):
    eventos = []
    svc.bus.agregar_oyente(eventos.append)
    p.procesar_linea(lectura({"temp": 20}, seq=1))
    tipos = [e["type"] for e in eventos]
    assert "reading" in tipos and "device" in tipos
