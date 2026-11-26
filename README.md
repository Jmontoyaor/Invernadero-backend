# Invernadero-backend

Backend de monitoreo y control de un invernadero. Los nodos de sensores envían tramas por LoRa a un gateway
STM32; el gateway las entrega por USB serie al backend, y el backend responde por el mismo puerto con
comandos a los actuadores, esperando el acuse (ACK) del nodo. El transporte es **solo serie**: no hay MQTT
ni broker.

## Arquitectura

```
 Nodos (sensores + actuadores)
        |  LoRa
        v
 Gateway STM32 ==== USB serie 115200 ====+
                                         |   (lecturas, latidos, ACK  ^  comandos)
 +---------------------------------------v--------------------------------------------+
 | Backend (FastAPI)                                                                  |
 |                                                                                    |
 |  [ COMUNICA ]                                                                      |
 |   comunicacion/serial_lector.py  o  simulador.py     (misma interfaz de transporte)|
 |   comunicacion/protocolo.py      tramas V1 + HMAC8                                 |
 |   comunicacion/sincronizacion.py duplicados, reinicio de SEQ, desorden, reloj      |
 |   ingesta/procesador.py          parsear > dispositivo > HMAC > sync > validar     |
 |                                  > guardar > control                               |
 |                |                                                                   |
 |                v                                                                   |
 |  [ RESPUESTA A CAMBIO ]                                                            |
 |   control/reglas.py      umbrales + histéresis (funciones puras)                   |
 |   control/motor.py       enfriamiento por (nodo, actuador), crea comandos          |
 |   control/despachador.py envía por el transporte, espera ACK (5 s x 3), estados    |
 |                |                                                                   |
 |                v                                                                   |
 |  [ REPORT ]                                                                        |
 |   reportes/generador.py  resumen por nodo y sensor, % fuera de umbral, comandos    |
 |   api/*.py               REST bajo /api  +  WebSocket /ws/live (tiempo real)       |
 |   frontend/              panel web sin dependencias externas, servido en "/"       |
 |                                                                                    |
 |  db/ + modelos/          SQLAlchemy 2.0 + Alembic (SQLite o PostgreSQL)            |
 +------------------------------------------------------------------------------------+
```

El flujo de una lectura: la línea llega al transporte, `procesar_linea` la valida y la guarda, el motor de
control evalúa los umbrales y, si corresponde, crea un comando; el despachador lo escribe en el puerto y
marca `CONFIRMED` cuando llega el ACK del nodo (o `FAILED` tras 3 intentos sin respuesta). Cada lectura,
cambio de dispositivo y cambio de estado de comando se publica por `/ws/live`.

El protocolo completo de tramas está en [`docs/protocolo.md`](docs/protocolo.md).

## Requisitos

- Python 3.11 o superior y [uv](https://docs.astral.sh/uv/).
- Para el gateway real: el STM32 conectado por USB (puerto del ST-LINK, por ejemplo `/dev/ttyACM0`).

```bash
uv sync
```

## Configuración

Variables de entorno con prefijo `INVERNADERO_` o un archivo `.env` (plantilla en
[`docs/env.ejemplo`](docs/env.ejemplo)).

| Variable | Por defecto | Descripción |
|----------|-------------|-------------|
| `INVERNADERO_DATABASE_URL` | `sqlite:///./invernadero.db` | Base de datos (`postgresql+psycopg://...` para Postgres) |
| `INVERNADERO_SERIAL` | `off` | `off`, `sim`, `auto` o una ruta de puerto (`/dev/ttyACM0`) |
| `INVERNADERO_KEY` | `INVERNADERO_KEY_2026` | Clave del HMAC de las tramas |
| `INVERNADERO_SIM_SEMILLA` | aleatoria | Semilla del simulador |
| `INVERNADERO_ACK_TIMEOUT_S` / `INVERNADERO_ACK_INTENTOS` | `5` / `3` | Espera del ACK y reintentos |
| `INVERNADERO_OFFLINE_TRAS_S` | `90` | Segundos sin tramas para marcar un nodo OFFLINE |

Al arrancar, la aplicación aplica las migraciones de Alembic (o crea las tablas si la base es SQLite en
memoria) y, si no hay dispositivos, siembra `NODO-01`, `NODO-02` y `NODO-03` con umbrales globales de pH,
temperatura, humedad y humedad de suelo.

## Ejecución con el gateway simulado

No necesita hardware. El simulador emite lecturas firmadas cada ~2 s, latidos cada 30 s, algún duplicado y
alguna trama con HMAC inválido. El pH deriva hacia arriba hasta cruzar 6,5: la regla pide
`dosificador_acido:5`, el nodo simulado responde ACK y el pH baja.

```bash
INVERNADERO_SERIAL=sim uv run uvicorn app.main:app --port 8000
# panel:   http://localhost:8000/
# docs API: http://localhost:8000/docs
```

Herramientas sueltas:

```bash
uv run python -m app.comunicacion.simulador --imprimir --n 20 --semilla 7   # solo imprime tramas
uv run alembic upgrade head                                                  # migraciones a mano
```

## Ejecución con el gateway real

```bash
INVERNADERO_SERIAL=auto uv run uvicorn app.main:app --port 8000
# o con la ruta explícita:
INVERNADERO_SERIAL=/dev/ttyACM0 uv run uvicorn app.main:app --port 8000
```

`auto` busca `/dev/serial/by-id/*STLink*if02` y, si no existe, `ttyACM*`/`ttyUSB*`. Si el USB se desconecta,
el lector reintenta cada 2 s. Solo un programa puede abrir el puerto: cerrar antes cualquier monitor serie.
El usuario debe tener permiso sobre el puerto (grupo `dialout`).

Para reprocesar una captura guardada, o leer el puerto sin la API:

```bash
uv run python -m app.comunicacion.serial_lector --archivo captura.txt    # o '-' para stdin
uv run python -m app.comunicacion.serial_lector --puerto /dev/ttyACM0
```

Sin la API no corre el despachador, por lo que los comandos que cree la regla quedan en `PENDING`.

También se pueden inyectar líneas por HTTP, igual que si llegaran por el puerto:

```bash
curl -X POST localhost:8000/api/readings/raw -H 'content-type: application/json' \
  -d '{"line": "V1|R|NODO-01|42|1795704000|temp=24.5;hum=71.2;ph=6.1;ec=1.8;luz=12000;co2=650;suelo=40|1e114b92", "synthetic": true}'
```

## Ejecución con Docker

```bash
docker compose up --build
# API y panel en http://localhost:8000  (INVERNADERO_SERIAL=sim por defecto, base PostgreSQL 16)
```

Para el gateway real, descomentar `devices: - /dev/ttyACM0:/dev/ttyACM0` en `docker-compose.yml` y poner
`INVERNADERO_SERIAL=auto`.

> **Nota:** `docker-compose.yml` y el `Dockerfile` **no se ejecutaron localmente** (esta máquina no tiene
> Docker). Tampoco se probó la ejecución contra PostgreSQL; las pruebas y la verificación usan SQLite. La
> migración inicial usa solo tipos genéricos de SQLAlchemy.

## API

| Método y ruta | Descripción |
|---------------|-------------|
| `GET /api/health` | Estado, transporte activo y base de datos |
| `GET/POST /api/devices`, `PATCH /api/devices/{id}` | Dispositivos con estado ONLINE/OFFLINE y último valor por sensor |
| `GET /api/readings?device_id&sensor&since&limit` | Lecturas |
| `POST /api/readings/raw` | Procesa una línea cruda `{line, synthetic}` |
| `GET/POST /api/thresholds`, `PUT/DELETE /api/thresholds/{id}` | Umbrales y reglas |
| `GET/POST /api/commands` | Historial y comandos manuales (pasan por el despachador) |
| `GET /api/reports?from&to&device_id&format=json\|csv` | Reporte del periodo (por defecto, 24 h) |
| `WS /ws/live` | Eventos `{type: "reading" \| "command" \| "device", data}` |

## Pruebas

```bash
uv run pytest -q
```

Cubren el protocolo (ejemplo con HMAC real), sincronización, validación, motor de control (histéresis,
enfriamiento, sobrescritura por nodo), despachador (ACK, reintentos, FAILED, ERR), el ciclo completo con el
simulador en proceso, la API (incluido el WebSocket) y la migración de Alembic sobre un SQLite temporal.

## Decisiones de diseño

- Las lecturas fuera de orden se guardan marcadas (`out_of_order`) pero **nunca** disparan control.
- Un umbral propio de un nodo reemplaza al global del mismo sensor.
- Si una regla se dispara durante el enfriamiento del actuador, no se consume: se reintenta con la lectura
  siguiente cuando el enfriamiento termina (siempre que el valor siga fuera de la banda).
- Todas las fechas se guardan en UTC; la API las entrega en ISO 8601 con sufijo `Z`.
- En SQLite las sesiones se serializan con un cerrojo (una sola conexión compartida entre hilos).
