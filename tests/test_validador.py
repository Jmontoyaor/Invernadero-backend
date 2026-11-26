from app.ingesta import validador


def test_los_valores_dentro_de_rango_se_aceptan_todos_con_su_unidad():
    r = validador.validar({"temp": 24.5, "hum": 71, "ph": 6.1, "ec": 1.8, "luz": 12000, "co2": 650, "suelo": 40})
    assert not r.rechazada and len(r.validos) == 7 and r.descartados == []
    assert validador.unidad_de("temp") == "°C" and validador.unidad_de("ec") == "mS/cm"


def test_un_campo_fuera_de_rango_o_desconocido_se_descarta_y_los_demas_se_conservan():
    r = validador.validar({"temp": 99.0, "ph": 6.0, "viento": 3.0})
    assert r.validos == {"ph": 6.0}
    motivos = dict(r.descartados)
    assert "fuera de rango" in motivos["temp"] and motivos["viento"] == "sensor desconocido"
    assert not r.rechazada


def test_si_ningun_campo_es_valido_la_trama_se_rechaza():
    r = validador.validar({"ph": 15.0, "hum": -1.0, "x": 1.0})
    assert r.rechazada and "ph" in r.motivo()


def test_los_limites_exactos_son_validos_y_nan_o_infinito_no():
    assert validador.validar({"temp": -10.0, "hum": 100.0}).validos == {"temp": -10.0, "hum": 100.0}
    r = validador.validar({"ph": float("nan"), "ec": float("inf")})
    assert r.rechazada
