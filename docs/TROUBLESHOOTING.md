# Solución de problemas — gateway Clima Casa

> **Plataforma:** desde 2026-12-15 el firmware es **MicroPython v1.22.1**. El
> firmware C++/Arduino queda en la rama `arduino-legacy`.

Primero, el diagnóstico rápido:

- **Serial** (`python tools/deploy.py logs`, sin Ctrl-C): al arrancar imprime el
  motivo del reset (`reinicio: hw=… app=…`), la memoria tras cada etapa
  (`mem: tras …`), el WiFi y la hora NTP. Cada minuto imprime las líneas `estado`
  (memoria, WiFi, BLE y una por sensor).
- **`http://<ip>/api/status`:** memoria (actual y mínimo), WiFi, hora, BLE,
  sensores, RTD y los últimos 32 eventos del log.
- **`python tools/deploy.py lasterror`:** último error de la app (`/lasterror.txt`).

---

## WiFi

### El SSID termina en espacio (`"IA-KJ "`)

El SSID de la casa tiene un **espacio al final**. En `device/secrets.py` hay que
escribirlo exacto, con el espacio dentro de las comillas:

```python
WIFI_SSID = "IA-KJ "   # ← el espacio final es parte del nombre
```

El firmware no recorta el SSID. Para comprobarlo, al conectar imprime el largo:

```
[wifi] conectando a "IA-KJ " (6 caracteres)…
```

Si dice **5 caracteres**, falta el espacio. El síntoma es que nunca conecta y el
serial muestra `sin conexión tras 20 s: no_ap_found (…)`.

### La conexión se cae al iniciar el WiFi con alimentación solo por USB

Al encender la radio WiFi, el ESP32 tiene picos de consumo de varios cientos de mA.
Por el micro-USB, sobre todo con cables largos o puertos de PC, el voltaje cae y
pasa una de estas cosas:

- el chip se reinicia (el siguiente arranque muestra un reset inesperado), o
- el puerto serial se desconecta y la consola se cae.

**Solución:** alimentar la tarjeta con una **fuente externa de 9–12 V y al menos 1 A**
por la entrada de 5–24 VDC (el regulador de la tarjeta la baja). El USB se puede
dejar conectado al mismo tiempo para la consola y el REPL. MicroPython 1.22 no
distingue el brownout en `machine.reset_cause()`: un reinicio con `hw` distinto de
`pwron`/`soft` y sin motivo de la app apunta a la alimentación.

---

## Flasheo por USB: NO es posible en esta tarjeta

### Estado (diagnóstico cerrado el 2026-12-15)

| Prueba | Resultado |
|---|---|
| `esptool flash_id` en download mode, con stub | flash_id `00`, luego `FF`: la flash no responde |
| Lo mismo sin stub (`--no-stub`) | Igual: `00` / `FF` |
| eFuse `set_flash_voltage 3.3V` | **Ya quemado** (`XPD_SDIO_FORCE = True`). **No lo resolvió** |
| Arranque normal (desde la flash) | Funciona perfecto: MicroPython v1.22.1 corre sin problemas |

**Conclusiones:**

- La hipótesis de GPIO12/MTDI (flash a 1,8 V) **queda descartada**: con el eFuse
  quemado, GPIO12 ya no influye en el voltaje de la flash y la falla sigue.
- **No se puede flashear por USB**: ni otro firmware ni actualizar MicroPython.
  La tarjeta queda con **MicroPython v1.22.1** (Generic ESP32) y todo el código del
  proyecto debe ser compatible con esa versión.
- El código se sube **por el REPL**, que no necesita download mode: `mpremote`,
  Thonny o `tools/deploy.py`.
- ⚠ **El eFuse es irreversible**: este ESP32 queda con la flash fija a 3,3 V. Es lo
  correcto para el WROOM-32D, así que no tiene efectos negativos.

### Causa raíz: pendiente

**Sospecha actual:** GPIO9/GPIO10 (SD2/SD3) están cableados al **MAX3232** (RS232
TX/RX). En el WROOM-32D esos pines son líneas de la flash interna (HD/WP). En download
mode el ROM accede a la flash de forma distinta al arranque normal. Si el MAX3232
fuerza un nivel en HD o WP, la flash puede quedar en *hold* o ignorar los comandos,
y se lee `00`/`FF`.

Pruebas pendientes (cuando se quiera recuperar el flasheo por USB):

1. Con la tarjeta en download mode (BOOT + EN), medir GPIO9 y GPIO10: deberían
   estar en alto.
2. Aislar el MAX3232: levantar su alimentación o cortar la pista hacia SD2/SD3, y
   repetir `esptool.py flash_id`.
3. Si se confirma, la corrección es de hardware en la próxima revisión de la
   tarjeta: **no conectar nada a GPIO6–11** en el WROOM-32D.

### Cómo recuperar acceso si el programa se cuelga

Sin download mode, el REPL es la **única** vía de acceso. El watchdog de ESP32 no
se detiene con Ctrl-C ni con soft reboot (Ctrl-D): solo un reset de hardware lo apaga.

1. `python tools/deploy.py safe` (crea `/safemode` y hace `machine.reset()`).
2. Si eso no responde: mantener **BOOT** presionado, pulsar **EN**, soltar BOOT
   a los ~3 s. `main.py` ve el botón y no arranca la app ni el WDT.
3. Ya en modo seguro, el REPL queda libre para Thonny o `mpremote`. Para volver:
   `python tools/deploy.py run`.

⚠ Si se pulsa Ctrl-C con la app corriendo, el REPL responde pero el WDT sigue
activo: la tarjeta se reinicia sola a los 90 s.

## PT100 / MAX31865

> El driver MicroPython llega en la fase M2; esta sección describe lo previsto.

Cada 30 s el serial imprimirá una línea por canal con T y R. **Referencia**
(medida en esta tarjeta con MicroPython y SoftSPI en los mismos pines):

| Canal | T | R |
|---|---|---|
| RTD1 (HSPI 14/13/12, CS 2) | 27,50 °C | 110,70 Ω |
| RTD2 (VSPI 18/23/19, CS 5) | 28,83 °C | 111,21 Ω |

Juntas, las dos sondas difieren ~1,3 °C. Es un offset propio de cada sonda: se
corrige con la calibración, no en el driver.

| Síntoma | Causa probable | Qué hacer |
|---|---|---|
| Config leída `0x00` o `0xFF` | MISO sin señal, CS o reloj mal, chip sin alimentación | Revisar `config.RTD` y la alimentación de 5 V del MAX31865 |
| Errores SPI intermitentes con `RTD_SPI_MODE = "hw"` | Flancos lentos por los diodos | Bajar `RTD_SPI_BAUD` (p. ej. 200000) o volver a `"soft"` |
| Falla `REFIN- bajo (FORCE- abierto)` | FORCE− o RTDIN− sueltos | Revisar el jumper 2/3 y las borneras (rojo F+, rojo RTDIN+, azul RTDIN−) |
| Fuera de rango con R≈430 Ω | Sonda abierta | Revisar el cable de la PT100 |
| Fuera de rango con R≈0 Ω | Sonda en corto | Revisar el cable de la PT100 |
| T estable pero ~2,5 °C de diferencia con la referencia | Rref distinta de 430 Ω o jumpers en 2 hilos | Medir Rref, revisar los jumpers ("3" y "2/3 wire" cerrado, "2 Wire" abierto) |

Comprobación rápida de Rref: a ~25 °C una PT100 marca ~109,7 Ω. Si la lectura de R
está desplazada en la misma proporción en los dos canales, la Rref no es 430 Ω.

---

## BLE

La línea `BLE: N anuncios, N BTHome, N nuevos, N dup, N perdidos, N sensores` sale
cada minuto; el detalle está en `/api/status` → `ble`.

| Síntoma | Qué revisar |
|---|---|
| `0 BTHome` | Los sensores no están en BTHome v2. Ver `docs/FLASHEO_PVVX.md` |
| `encrypted` sube | El sensor tiene bindkey: quitar el cifrado en pvvx |
| `invalid` sube | Formato BTHome v1 o anuncio mal formado |
| `dropped` sube mucho | La tarea no vacía la cola a tiempo (lazo bloqueado); subir `BLE_RING_SLOTS` |
| `el escaneo se detuvo; relanzando` frecuente | Revisar la memoria en `/api/status`; no es lo normal |
| `no arrancó` en el log `ble` | Poca memoria al iniciar NimBLE: revisar `mem.stages` |
| Sensor en "sin asignar" | Copiar la MAC en `device/config.py` → `CHANNELS` y desplegar |
