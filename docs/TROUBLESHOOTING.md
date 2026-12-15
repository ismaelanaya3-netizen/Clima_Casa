# Solución de problemas — gateway Clima Casa

Primero, el diagnóstico rápido:

- **Serial (115200):** al arrancar imprime el motivo del reset (`reset: power_on /
  none`), el heap después de cada etapa (`heap tras …`), el WiFi, la hora NTP y, cada
  30 s, la línea `rtd` de cada PT100. Cada minuto imprime una línea de estado `sys`
  y otra `ble`.
- **`http://<ip>/api/status`:** heap libre y mínimo histórico, WiFi, hora, BLE,
  sensores, RTD y los últimos 32 eventos del log.

---

## WiFi

### El SSID termina en espacio (`"IA-KJ "`)

El SSID de la casa tiene un **espacio al final**. En `include/secrets.h` hay que
escribirlo exacto, con el espacio dentro de las comillas:

```cpp
#define SECRET_WIFI_SSID "IA-KJ "   // ← el espacio final es parte del nombre
```

El firmware no recorta el SSID. Para comprobarlo, al conectar imprime el largo:

```
[wifi] conectando a "IA-KJ " (6 caracteres)…
```

Si dice **5 caracteres**, falta el espacio. El síntoma es que nunca conecta y el
serial muestra `sin conexión tras 20 s (motivo 201)` (201 = no encontró la red).

### La conexión se cae al iniciar el WiFi con alimentación solo por USB

Al encender la radio WiFi, el ESP32 tiene picos de consumo de varios cientos de mA.
Por el micro-USB, sobre todo con cables largos o puertos de PC, el voltaje cae y
pasa una de estas cosas:

- el chip se reinicia (el siguiente arranque dice `reset: brownout`), o
- el puerto serial se desconecta y la consola se cae.

**Solución:** alimentar la tarjeta con una **fuente externa de 9–12 V y al menos 1 A**
por la entrada de 5–24 VDC (el regulador de la tarjeta la baja). El USB se puede
dejar conectado al mismo tiempo para la consola y el flasheo. `/api/status`
muestra `"reset": {"hw": "brownout", "unexpected": true}` si volvió a pasar.

---

## Flasheo

### `esptool`: "Failed to communicate with the flash chip"

**Sospecha:** GPIO12 (MTDI) está en **alto** al entrar en modo descarga. GPIO12 es
pin de arranque: si está en alto durante el reset, el ESP32 alimenta la flash
interna a **1,8 V** en vez de 3,3 V y no puede leerla. En esta tarjeta GPIO12 es el
**MISO del MAX31865 #1** (canal `rtd_culata`), y algo en esa línea puede estar
llevándolo a alto.

**Procedimiento (de menor a mayor riesgo):**

1. **Medir GPIO12.** Con la tarjeta alimentada y **EN presionado** (chip en reset),
   medir el voltaje de GPIO12 contra GND.
   - Menos de ~0,8 V: GPIO12 no es la causa. Revisar el cable, el puerto, BOOT/EN y
     probar `--baud 115200`.
   - Más de ~2 V: se confirma la sospecha. Seguir al paso 2.
2. **Prueba con resistencia.** Poner temporalmente **1 kΩ entre GPIO12 y GND solo
   durante el flasheo**: mantener BOOT, pulsar y soltar EN, flashear y retirar la
   resistencia.
   - Si así flashea bien, la causa queda confirmada.
   - Con CS en alto el SDO del MAX31865 queda en alta impedancia, así que la
     resistencia no pelea con él durante el arranque.
3. **Arreglo reversible (preferible).** Si la causa está confirmada, poner una
   resistencia **fija** de 4,7–10 kΩ de GPIO12 a GND.
   - Antes, comprobar que las lecturas de `rtd_culata` siguen bien: `health: ok` y
     `spi_errors: 0` en `/api/status`.
4. **Arreglo definitivo por eFuse (IRREVERSIBLE).** Solo si el paso 3 no es viable.
   Fija la flash a 3,3 V y hace que el chip ignore GPIO12 al arrancar:

   ```bash
   espefuse.py --port <PUERTO> summary            # revisar XPD_SDIO_* antes
   espefuse.py --port <PUERTO> set_flash_voltage 3.3V
   ```

   - El WROOM-32D lleva flash de 3,3 V, así que este valor es el correcto para el
     módulo.
   - Un eFuse **no se puede revertir**: ese ESP32 queda así para siempre.
   - Anotar en el README la fecha y la tarjeta en la que se hizo.

### El flasheo falla por GPIO2 (CS del MAX31865 #1)

GPIO2 debe estar en bajo o flotante para entrar en modo descarga. Si `esptool` no
logra sincronizar, mantener **BOOT** presionado durante toda la carga.

---

## PT100 / MAX31865

Cada 30 s el serial imprime una línea por canal:

```
[rtd] RTD1 culata: T=27.50 °C  R=110.70 Ω  raw=8436
[rtd] RTD2 exterior: T=28.83 °C  R=111.21 Ω  raw=8475
```

**Referencia** (medida en esta tarjeta con MicroPython y SoftSPI en los mismos pines):

| Canal | T | R |
|---|---|---|
| RTD1 (HSPI 14/13/12, CS 2) | 27,50 °C | 110,70 Ω |
| RTD2 (VSPI 18/23/19, CS 5) | 28,83 °C | 111,21 Ω |

Juntas, las dos sondas difieren ~1,3 °C. Es un offset propio de cada sonda: se
corrige con la calibración (`docs/CALIBRACION.md`), no en el driver.

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| `el MAX31865 no responde (config leída 0x00)` o `0xFF` | MISO sin señal, CS o reloj mal, chip sin alimentación | Revisar los pines en `board_pins.h` y la alimentación de 5 V del MAX31865 |
| `error SPI` intermitente, `spi_errors` sube | Flancos lentos por los diodos | Bajar `kRtdSpiHz` en `app_config.h` (p. ej. 200000) |
| `falla 0x..: REFIN- bajo (FORCE- abierto)` | FORCE− o RTDIN− sueltos | Revisar el jumper 2/3 y las borneras (rojo F+, rojo RTDIN+, azul RTDIN−) |
| `fuera de rango` con R≈430 Ω | Sonda abierta | Revisar el cable de la PT100 |
| `fuera de rango` con R≈0 Ω | Sonda en corto | Revisar el cable de la PT100 |
| T estable pero ~2,5 °C de diferencia con la referencia | Rref distinta de 430 Ω o jumpers en 2 hilos | Medir Rref, revisar los jumpers ("3" y "2/3 wire" cerrado, "2 Wire" abierto) |

Comprobación rápida de Rref: a ~25 °C una PT100 marca ~109,7 Ω. Si la lectura de R
está desplazada en la misma proporción en los dos canales, la Rref no es 430 Ω.

---

## BLE

| Síntoma | Qué revisar |
|---|---|
| `ble: … BTHome 0` | Los sensores no están en BTHome v2. Ver `docs/FLASHEO_PVVX.md` |
| `cifrados` sube | El sensor tiene bindkey: quitar el cifrado en pvvx |
| `inválidos` sube | Formato BTHome v1 o el tipo de anuncio equivocado |
| `el escaneo se detuvo; reiniciando` frecuente | Revisar el heap en `/api/status`; avisar (no es lo normal) |
| Sensor en "sin asignar" | Copiar la MAC en `src/core/channels.cpp` |
