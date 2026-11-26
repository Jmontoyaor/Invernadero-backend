import hmac
from hashlib import sha256

import pytest

from app.comunicacion import protocolo
from app.comunicacion.protocolo import TramaAck, TramaComando, TramaInvalida, TramaLatido, TramaLectura

CLAVE = "INVERNADERO_KEY_2026"
TEXTO_FIRMADO = "V1|R|NODO-01|42|1795704000|temp=24.5;hum=71.2;ph=6.1;ec=1.8;luz=12000;co2=650;suelo=40"
HMAC_EJEMPLO = "1e114b92"
LINEA_EJEMPLO = f"{TEXTO_FIRMADO}|{HMAC_EJEMPLO}"


def test_el_ejemplo_de_la_documentacion_tiene_el_hmac_calculado_de_forma_independiente():
    esperado = hmac.new(CLAVE.encode(), TEXTO_FIRMADO.encode(), sha256).hexdigest()[:8]
    assert esperado == HMAC_EJEMPLO
    valores = {"temp": 24.5, "hum": 71.2, "ph": 6.1, "ec": 1.8, "luz": 12000, "co2": 650, "suelo": 40}
    assert protocolo.construir_lectura("NODO-01", 42, 1795704000, valores, CLAVE) == LINEA_EJEMPLO


def test_parsear_una_lectura_valida_devuelve_la_trama_y_el_hmac_verifica():
    t = protocolo.parsear(LINEA_EJEMPLO + "\r\n")
    assert isinstance(t, TramaLectura)
    assert (t.device_id, t.seq, t.ts) == ("NODO-01", 42, 1795704000)
    assert t.valores == {"temp": 24.5, "hum": 71.2, "ph": 6.1, "ec": 1.8, "luz": 12000.0, "co2": 650.0,
                         "suelo": 40.0}
    assert t.rssi is None
    assert protocolo.verificar_hmac(t, CLAVE)


def test_un_hmac_alterado_o_una_clave_distinta_no_verifica():
    alterada = LINEA_EJEMPLO[:-1] + ("0" if LINEA_EJEMPLO[-1] != "0" else "1")
    assert not protocolo.verificar_hmac(protocolo.parsear(alterada), CLAVE)
    assert not protocolo.verificar_hmac(protocolo.parsear(LINEA_EJEMPLO), "OTRA_CLAVE")


def test_un_dato_alterado_con_el_hmac_original_no_verifica():
    manipulada = LINEA_EJEMPLO.replace("ph=6.1", "ph=7.9")
    assert not protocolo.verificar_hmac(protocolo.parsear(manipulada), CLAVE)


def test_el_rssi_del_gateway_se_separa_y_no_forma_parte_del_texto_firmado():
    t = protocolo.parsear(LINEA_EJEMPLO + "|-87")
    assert t.rssi == -87
    assert t.hmac_recibido == HMAC_EJEMPLO
    assert protocolo.verificar_hmac(t, CLAVE)


def test_la_basura_antes_de_la_trama_se_tolera():
    t = protocolo.parsear("\x00\xffxx" + LINEA_EJEMPLO)
    assert isinstance(t, TramaLectura) and t.seq == 42
    assert protocolo.verificar_hmac(t, CLAVE)


def test_una_version_desconocida_se_rechaza_con_motivo():
    with pytest.raises(TramaInvalida, match="version"):
        protocolo.parsear(LINEA_EJEMPLO.replace("V1|", "V2|", 1))


def test_las_lineas_de_diagnostico_vacias_o_ajenas_no_son_tramas():
    assert protocolo.parsear("# gateway listo") is None
    assert protocolo.parsear("") is None
    assert protocolo.parsear("hola mundo") is None


def test_una_trama_con_campos_de_menos_o_valores_no_numericos_es_invalida():
    with pytest.raises(TramaInvalida):
        protocolo.parsear("V1|R|NODO-01|42|1795704000|1e114b92")
    with pytest.raises(TramaInvalida, match="no numerico"):
        protocolo.parsear("V1|R|NODO-01|42|0|temp=abc|1e114b92")
    with pytest.raises(TramaInvalida, match="HMAC"):
        protocolo.parsear("V1|R|NODO-01|42|0|temp=1|zzzz")


def test_latido_ack_y_comando_se_construyen_y_se_parsean_con_hmac_valido():
    lat = protocolo.parsear(protocolo.construir_latido("NODO-01", 43, 1795704030, 3870, CLAVE, -70))
    assert isinstance(lat, TramaLatido) and lat.bateria_mv == 3870 and lat.rssi == -70
    assert protocolo.verificar_hmac(lat, CLAVE)

    ack = protocolo.parsear(protocolo.construir_ack("NODO-01", 7, "ERR", CLAVE))
    assert isinstance(ack, TramaAck) and (ack.cmd_id, ack.estado) == (7, "ERR")
    assert protocolo.verificar_hmac(ack, CLAVE)

    linea = protocolo.construir_comando("NODO-01", 7, "dosificador_acido", "5", CLAVE)
    assert linea == "V1|C|NODO-01|7|dosificador_acido|5|4e53990c"
    cmd = protocolo.parsear(linea)
    assert isinstance(cmd, TramaComando) and (cmd.actuador, cmd.valor) == ("dosificador_acido", "5")
    assert protocolo.verificar_hmac(cmd, CLAVE)


def test_un_ack_con_estado_desconocido_se_rechaza():
    linea = protocolo.a_linea(TramaAck("NODO-01", cmd_id=1, estado="TAL"), CLAVE)
    with pytest.raises(TramaInvalida, match="ack"):
        protocolo.parsear(linea)
