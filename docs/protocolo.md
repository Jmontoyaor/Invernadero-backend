# Protocolo de tramas v1

Enlace nodo -> LoRa -> gateway STM32 -> USB serie (115200 8N1) -> backend, y el camino de vuelta
backend -> gateway -> nodo para los comandos. Implementacion: `app/comunicacion/protocolo.py`.

## Formato general

- Texto ASCII, una trama por linea, terminada en `\n`. Campos separados por `|`.
- El primer campo es la version (`V1`) y el segundo el tipo de trama (`R`, `H`, `A`, `C`).
- Las tramas firmadas por el nodo terminan en **HMAC8** y el gateway puede agregar `|RSSI` al final.
- Las lineas que empiezan con `#` son diagnosticos del gateway y se descartan.
- Se tolera basura antes de `V1|` (por ejemplo un byte suelto): el backend busca la trama en la linea con
  una expresion regular.
- Una version distinta de `V1` se rechaza con el motivo `version de protocolo no soportada`.

## Firma (HMAC8)

```
HMAC8 = primeros 8 caracteres hex de HMAC-SHA256(clave, "|".join(campos anteriores al HMAC))
```

- La clave se configura con `INVERNADERO_KEY` (por defecto `INVERNADERO_KEY_2026`).
- El RSSI que agrega el gateway **no** forma parte del texto firmado: se quita antes de verificar.
- La comparacion usa `hmac.compare_digest` (tiempo constante). La trama con HMAC invalido se rechaza
  y no actualiza el estado del dispositivo.

## Tramas

| Tipo | Sentido | Formato |
|------|---------|---------|
| `R` lectura | nodo -> backend | `V1\|R\|DEVICE_ID\|SEQ\|TS\|clave=valor;clave=valor\|HMAC8[\|RSSI]` |
| `H` latido | nodo -> backend | `V1\|H\|DEVICE_ID\|SEQ\|TS\|BATT_MV\|HMAC8[\|RSSI]` |
| `A` acuse | nodo -> backend | `V1\|A\|DEVICE_ID\|CMD_ID\|OK\|HMAC8[\|RSSI]` (estado `OK` o `ERR`) |
| `C` comando | backend -> nodo | `V1\|C\|DEVICE_ID\|CMD_ID\|ACTUADOR\|VALOR\|HMAC8` |

Campos:

- `DEVICE_ID`: identificador registrado en la tabla `devices` (por ejemplo `NODO-01`).
- `SEQ`: contador de tramas del nodo, 0..65535, da la vuelta. Lo comparten lecturas y latidos.
- `TS`: epoch en segundos del reloj del nodo, o `0` si el nodo no tiene RTC.
- Sensores de `R`: `temp` (°C), `hum` (%), `ph`, `ec` (mS/cm), `luz` (lx), `co2` (ppm), `suelo` (%).
- `BATT_MV`: tension de bateria en milivoltios.
- `CMD_ID`: entero por dispositivo que asigna el backend (incrementa de 1 en 1); el acuse lo repite.
- `ACTUADOR`/`VALOR`: por ejemplo `riego`/`ON`, `dosificador_acido`/`5`.

## Ejemplo con HMAC real

Clave `INVERNADERO_KEY_2026`. Texto firmado:

```
V1|R|NODO-01|42|1795704000|temp=24.5;hum=71.2;ph=6.1;ec=1.8;luz=12000;co2=650;suelo=40
```

Trama completa (HMAC8 = `1e114b92`), y con RSSI agregado por el gateway:

```
V1|R|NODO-01|42|1795704000|temp=24.5;hum=71.2;ph=6.1;ec=1.8;luz=12000;co2=650;suelo=40|1e114b92
V1|R|NODO-01|42|1795704000|temp=24.5;hum=71.2;ph=6.1;ec=1.8;luz=12000;co2=650;suelo=40|1e114b92|-87
```

Otros ejemplos con la misma clave:

```
V1|H|NODO-01|43|1795704030|3870|6942e40b
V1|C|NODO-01|7|dosificador_acido|5|4e53990c
V1|A|NODO-01|7|OK|de1c2331
```

La prueba `tests/test_protocolo.py` recalcula estos valores de forma independiente.

## Sincronizacion (`app/comunicacion/sincronizacion.py`)

Estado por dispositivo, en memoria (se siembra desde la base al arrancar):

- **Duplicado**: el mismo `(dispositivo, SEQ)` dentro de los ultimos 64 SEQ. Se responde `DUPLICATE` y no se
  guarda nada. Ademas la base impone `UNIQUE(device_id, seq, boot, sensor)`.
- **Reinicio o vuelta del contador**: `SEQ == 0` o un SEQ que retrocede mas de 1000 incrementa el contador
  `boot` del dispositivo (sesion nueva).
- **Fuera de orden**: SEQ menor que el ultimo, dentro de la ventana y sin ser duplicado. Se guarda con
  `out_of_order = true` y **nunca** dispara control: un dato viejo no actua.
- **Tiempo**: `ts_received` es la hora UTC del servidor. Si `TS > 0` y `|TS - ahora| < 3600 s`, se guarda
  `ts_device = TS` y `offset_s = ahora - TS`; si no, `ts_device` queda nulo. La hora efectiva `ts` es
  `ts_device` si existe y `ts_received` en otro caso.

## Rangos fisicos (`app/ingesta/validador.py`)

| Sensor | Rango | Unidad |
|--------|-------|--------|
| temp | -10 .. 60 | °C |
| hum | 0 .. 100 | % |
| ph | 0 .. 14 | pH |
| ec | 0 .. 10 | mS/cm |
| luz | 0 .. 200000 | lx |
| co2 | 0 .. 10000 | ppm |
| suelo | 0 .. 100 | % |

Los sensores desconocidos y los valores fuera de rango se descartan campo por campo (con su motivo).
Si no queda ningun campo valido la trama se rechaza (`REJECTED`).

## Resultado de `procesar_linea`

`DISCARDED` (vacia, `#` o sin trama), `REJECTED` (formato, dispositivo, HMAC o validacion),
`HEARTBEAT`, `DUPLICATE`, `ACCEPTED` y `ACK`.

## Ciclo de un comando

```
PENDING -> SENT (intento 1) --5 s sin ACK--> SENT (intento 2) --5 s--> SENT (intento 3) --5 s--> FAILED
SENT --ACK OK--> CONFIRMED        SENT --ACK ERR--> ERROR
```
