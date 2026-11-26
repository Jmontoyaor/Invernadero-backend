import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import VALORES_OK, lectura


@pytest.fixture
def cliente(svc):
    with TestClient(app) as c:
        yield c


def test_la_salud_informa_transporte_base_y_dispositivos(cliente):
    h = cliente.get("/api/health").json()
    assert h["ok"] and h["transport"] == "off" and h["transport_active"] is False
    assert h["database"] == "sqlite" and h["devices"] == 3


def test_los_dispositivos_sembrados_se_listan_offline_hasta_recibir_una_trama(cliente):
    lista = cliente.get("/api/devices").json()
    assert [d["id"] for d in lista] == ["NODO-01", "NODO-02", "NODO-03"]
    assert all(d["link"] == "OFFLINE" and d["latest"] == {} for d in lista)

    r = cliente.post("/api/readings/raw", json={"line": lectura(VALORES_OK, seq=1, rssi=-77)})
    assert r.status_code == 200 and r.json()["status"] == "ACCEPTED" and r.json()["readings"] == 7
    d = cliente.get("/api/devices").json()[0]
    assert d["link"] == "ONLINE" and d["rssi"] == -77
    assert d["latest"]["ph"]["value"] == 6.1 and d["latest"]["temp"]["unit"] == "°C"
    assert d["last_seen"].endswith("Z")


def test_crear_y_editar_un_dispositivo(cliente):
    r = cliente.post("/api/devices", json={"id": "NODO-04", "name": "Vivero", "zone": "Exterior"})
    assert r.status_code == 201 and r.json()["active"] is True
    assert cliente.post("/api/devices", json={"id": "NODO-04"}).status_code == 409
    r = cliente.patch("/api/devices/NODO-04", json={"active": False, "name": "Vivero 2"})
    assert r.json()["active"] is False and r.json()["name"] == "Vivero 2"
    assert cliente.patch("/api/devices/NADA", json={"name": "x"}).status_code == 404


def test_el_ingreso_crudo_informa_rechazos_y_descartes(cliente):
    assert cliente.post("/api/readings/raw", json={"line": "# hola"}).json()["status"] == "DISCARDED"
    r = cliente.post("/api/readings/raw", json={"line": lectura({"temp": 20}, clave="MALA")}).json()
    assert r["status"] == "REJECTED" and "HMAC" in r["reason"]
    r = cliente.post("/api/readings/raw", json={"line": lectura({"temp": 20, "ph": 50}, seq=3)}).json()
    assert r["status"] == "ACCEPTED" and r["dropped"][0]["sensor"] == "ph"


def test_las_lecturas_se_filtran_por_dispositivo_sensor_y_limite(cliente):
    for seq in (1, 2, 3):
        cliente.post("/api/readings/raw", json={"line": lectura({"temp": 20 + seq, "hum": 50}, seq=seq)})
    filas = cliente.get("/api/readings", params={"device_id": "NODO-01", "sensor": "temp", "limit": 2}).json()
    assert [f["value"] for f in filas] == [23.0, 22.0]
    assert all(f["sensor"] == "temp" and f["ts"].endswith("Z") for f in filas)
    assert cliente.get("/api/readings", params={"device_id": "NODO-02"}).json() == []


def test_crud_de_umbrales(cliente):
    base = cliente.get("/api/thresholds").json()
    assert {u["sensor"] for u in base} == {"ph", "temp", "hum", "suelo"}
    nuevo = {"device_id": "NODO-01", "sensor": "co2", "max_value": 1200, "hysteresis": 50,
             "action_high": "ventilador:ON", "cooldown_s": 90}
    r = cliente.post("/api/thresholds", json=nuevo)
    assert r.status_code == 201
    tid = r.json()["id"]
    cambio = {**nuevo, "max_value": 1500}
    r = cliente.put(f"/api/thresholds/{tid}", json=cambio)
    assert r.status_code == 200 and r.json()["max_value"] == 1500
    assert cliente.get("/api/thresholds", params={"device_id": "NODO-01"}).json()[0]["id"] == tid
    assert cliente.delete(f"/api/thresholds/{tid}").status_code == 204
    assert cliente.put(f"/api/thresholds/{tid}", json=cambio).status_code == 404


def test_un_umbral_invalido_se_rechaza(cliente):
    base = {"sensor": "ph", "min_value": 7, "max_value": 6}
    assert cliente.post("/api/thresholds", json=base).status_code == 422
    assert cliente.post("/api/thresholds", json={"sensor": "viento", "max_value": 1}).status_code == 422
    assert cliente.post("/api/thresholds", json={"sensor": "ph", "action_high": "sin_valor"}).status_code == 422
    assert cliente.post("/api/thresholds", json={"sensor": "ph", "device_id": "NADA", "max_value": 7}
                        ).status_code == 404


def test_un_comando_manual_se_crea_con_origen_manual_y_se_lista(cliente):
    r = cliente.post("/api/commands", json={"device_id": "NODO-02", "actuator": "riego", "value": "ON"})
    assert r.status_code == 201
    c = r.json()
    assert c["origin"] == "MANUAL" and c["cmd_id"] == 1 and c["status"] in ("PENDING", "SENT")
    lista = cliente.get("/api/commands", params={"device_id": "NODO-02"}).json()
    assert [x["id"] for x in lista] == [c["id"]]
    assert cliente.post("/api/commands", json={"device_id": "NADA", "actuator": "riego", "value": "ON"}
                        ).status_code == 404
    assert cliente.post("/api/commands", json={"device_id": "NODO-02", "actuator": "a b", "value": "ON"}
                        ).status_code == 422


def test_una_lectura_de_ph_alto_crea_un_comando_de_regla_visible_en_la_api(cliente):
    cliente.post("/api/readings/raw", json={"line": lectura({"ph": 6.9}, seq=1)})
    lista = cliente.get("/api/commands", params={"limit": 10}).json()
    assert any(c["origin"] == "RULE" and c["actuator"] == "dosificador_acido" for c in lista)


def test_el_reporte_json_resume_lecturas_y_comandos_y_el_csv_se_descarga(cliente):
    for seq, ph in enumerate((6.0, 6.9, 6.2), start=1):
        cliente.post("/api/readings/raw", json={"line": lectura({"ph": ph, "temp": 22}, seq=seq)})
    rep = cliente.get("/api/reports", params={"device_id": "NODO-01"}).json()
    ph = next(r for r in rep["readings"] if r["sensor"] == "ph")
    assert ph["count"] == 3 and ph["min"] == 6.0 and ph["max"] == 6.9 and ph["last"] == 6.2
    assert ph["pct_out_of_threshold"] == pytest.approx(33.33, abs=0.01)
    assert rep["commands_by_status"] and rep["commands"][0]["actuator"] == "dosificador_acido"

    r = cliente.get("/api/reports", params={"device_id": "NODO-01", "format": "csv"})
    assert r.headers["content-type"].startswith("text/csv")
    lineas = r.text.strip().splitlines()
    assert lineas[0].startswith("kind,device_id,sensor") and any("command_summary" in l for l in lineas)


def test_el_websocket_en_vivo_recibe_eventos_de_lectura_y_comando(svc, cliente):
    with cliente.websocket_connect("/ws/live") as ws:
        for _ in range(100):                               # espera a que el servidor registre la suscripcion
            if svc.bus.n_suscriptores():
                break
            time.sleep(0.02)
        cliente.post("/api/readings/raw", json={"line": lectura({"ph": 6.9}, seq=1)})
        tipos = {}
        for _ in range(4):
            ev = ws.receive_json()
            tipos[ev["type"]] = ev["data"]
            if {"reading", "command", "device"} <= tipos.keys():
                break
    assert tipos["reading"]["device_id"] == "NODO-01"
    assert tipos["reading"]["readings"][0]["sensor"] == "ph"
    assert tipos["command"]["actuator"] == "dosificador_acido"
