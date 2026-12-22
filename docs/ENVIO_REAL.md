# Del modo prueba al envío real

Hoy el modo envío corre en seco (`SYNC_DRY_RUN = True`): se conecta por TLS a Google y
Telegram, pero no manda datos. Para el envío real faltan tres cosas tuyas (A, B y C)
y una mía (D, la fase 5 del firmware). A, B y C se pueden hacer ya, mientras corre la
prueba de 24 h: no tocan la tarjeta.

## A. Hoja de Google + Apps Script

1. En Google Drive, crea una hoja de cálculo nueva, p. ej. **Clima Casa – datos**.
2. En la hoja: **Extensiones → Apps Script**. Borra el contenido de `Código.gs` y pega
   el de [`apps_script/Code.gs`](../apps_script/Code.gs). Guarda (💾).
3. Genera un token largo en el PC:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(24))"
   ```

4. En Apps Script: **Configuración del proyecto** (⚙) → **Propiedades de la secuencia
   de comandos** → **Agregar propiedad**: nombre `TOKEN`, valor = el token del paso 3.
   Guarda.
5. **Implementar → Nueva implementación** → tipo (⚙) **Aplicación web**:
   - Ejecutar como: **Yo**.
   - Quién tiene acceso: **Cualquier persona**. Es necesario porque el gateway no
     inicia sesión en Google. Lo que protege la hoja es el token.
6. **Implementar** → autoriza con tu cuenta. Google avisa «Google no verificó esta
   app»: es tu propio script; **Configuración avanzada → Ir a … (no seguro)**.
7. Copia la **URL de la aplicación web** (termina en `/exec`, no en `/dev`).
8. Ábrela en el navegador: debe responder `{"ok":true,"service":"clima-casa",…}`.

⚠ Si cambias el código después, usa **Implementar → Administrar implementaciones →
✏ → Versión: Nueva versión**. Así se conserva la URL. Una «Nueva implementación»
crea otra URL.

## B. Bot de Telegram

1. En Telegram, abre **@BotFather** → `/newbot` → nombre (p. ej. *Clima Casa*) y
   usuario terminado en `bot` (p. ej. `clima_casa_bot`; debe ser único en Telegram). Copia el **token**
   (`123456789:AA…`).
2. Abre el chat con tu bot y envíale «hola». Un bot no puede escribirte primero.
   Para un grupo: agrega el bot al grupo y escribe un mensaje ahí.
3. Pon el token en `device/secrets.py` (paso C) y corre:

   ```bash
   python tools/check_services.py --chat-id
   ```

   Imprime la línea `TELEGRAM_CHAT_ID = "…"` lista para copiar. Un grupo tiene id
   negativo.

## C. `device/secrets.py` y prueba desde el PC

```python
API_TOKEN = "…"              # para editar la configuración desde el dashboard (fase 4)
APPS_SCRIPT_URL = "https://script.google.com/macros/s/…/exec"
APPS_SCRIPT_TOKEN = "…"      # el mismo valor que la propiedad TOKEN del script
TELEGRAM_BOT_TOKEN = "123456789:AA…"
TELEGRAM_CHAT_ID = "…"
```

```bash
python tools/check_services.py
```

Debe decir `✓ token aceptado; hoja: …` y `✓ mensaje de prueba enviado`, y llega
«Clima Casa: prueba de conexión ✓» a Telegram. La prueba de Apps Script no escribe
filas.

`secrets.py` no se versiona (`.gitignore`); `tools/deploy.py` lo sube a la tarjeta.

Con `SYNC_DRY_RUN = True` (el valor actual) **ninguna prueba escribe filas**: el
envío en vivo y `tlstest --path apps` mandan `{"token": …, "test": true}`, y
`Code.gs` responde `{"ok":true,"test":true,…}` antes de abrir la hoja para
escribir; el modo por reinicio solo abre TLS a los hosts de prueba.
`tlstest --path tg` llama a `getMe` (valida el token del bot) y no manda mensajes.

Con `SYNC_DRY_RUN = False` cada envío manda un lote de registros de 5 min
(`SYNC_LIVE_BATCH` = 72, 6 h) con `ts > cursor`. `Code.gs` escribe una fila por
registro en la pestaña del mes local (`2026-12`; la crea con encabezado si no
existe): `ts`, `fecha_utc`, `fecha_local` y `<canal>_t` / `<canal>_h` (vacío si
ese canal no tenía dato). Un `ts` que ya está en la pestaña se salta (no duplica).
El cursor empieza en 0: el primer envío real empieza por el registro **más viejo**
guardado y se pone al día de a 72 por envío.

Probar el camino real desde la tarjeta (0.7.7): con `APPS_SCRIPT_URL` y
`APPS_SCRIPT_TOKEN` en `secrets.py` y `deploy.py` hecho,
`python tools/deploy.py tlstest --load http://<ip> --path apps --gate`. Si falta
algo, la prueba no empieza y dice qué.


## D. Fase 5 (firmware, mío)

- **Modo envío real:** lee los pendientes (`ts > cursor`) en lotes y los manda con
  `POST` a la URL `/exec`. Sigue el 302 y lee la respuesta. Con `"ok": true` mueve
  el cursor a `last_ts`. Si algo falla, el cursor no se mueve y se reintenta en el
  ciclo siguiente: Apps Script ignora los ts repetidos, así que no hay duplicados.
- **Alertas y resúmenes por Telegram** (0.8.0): ver la sección E.
- Luego, en `config.py`: `SYNC_DRY_RUN = False`.

Desde 0.7.3 el envío del lote a Apps Script ya está (`sync/post.py`): por reinicio
(`SYNC_MODE = "reboot"`) o en vivo (`"live"`, ver [FIRMWARE.md](FIRMWARE.md)). Con
`SYNC_DRY_RUN = True` el modo en vivo manda solo `{"token": …, "test": true}`: sirve
para probar A (URL y token) sin escribir en la hoja. Las alertas por Telegram
llegan en 0.8.0 (sección E).

Formato del lote (lo que recibe `Code.gs`):

```json
{"token": "…", "device": "clima-casa", "fw": "0.6.0-mpy",
 "cols": ["hab_principal_t", "hab_principal_h", "…", "rtd_exterior_t"],
 "rows": [[1765684800, 27.84, 61.5, "…", 24.1]]}
```

Hoja resultante: una pestaña por mes local (`2026-12`), columnas `ts`, `fecha_utc`,
`fecha_local` y `<canal>_t` / `<canal>_h`.

## E. Telegram: alertas y resúmenes (0.8.0)

**Alerta «cuna muy caliente»** (canal `BABY_ID`, umbrales en `config.THRESHOLDS`,
editables con `POST /api/config`):

| Regla | Valor por defecto |
|---|---|
| Se activa con T ≥ `alert_t_on` sostenida `alert_min_s` | 30,0 °C, 900 s (15 min) |
| Se libera con T < `alert_t_off` y avisa «ya bajó» | 29,0 °C |
| Mínimo entre dos avisos de alerta (`alert_cooldown_s`) | 7200 s (2 h) |
| Silencio, hora local (`QUIET_START_H`–`QUIET_END_H`) | 22:00–06:00 |

- Un dato fuera del rango plausible del canal no cuenta. Una muestra sin dato no
  corta la cuenta de los 15 min; una por debajo de 30,0 °C sí.
- Una alerta que se activa durante el cooldown queda activa **sin aviso**, y su
  «ya bajó» tampoco se manda.
- En el silencio no se manda nada. Lo que pasa en ese tramo (alertas y «ya bajó»)
  queda en `/alerts.json` y sale en el resumen de las 7:00, no en mensajes sueltos
  después. Una alerta que **sigue activa a las 06:00** no se avisa entonces: la
  menciona solo el resumen de las 7:00, y desde ahí su «ya bajó» sí se manda.

**Resúmenes**, junto al envío horario de esa hora:

- 07:00 → la noche (22:00–06:00);
- 21:00 → el día (06:00–21:00).

Por cada canal con datos: mín–máx y promedio. En la cuna, además, el tiempo
≥ `alert_t_on`, la hora del pico y la diferencia cuna − exterior en ese pico.
También van las alertas silenciadas, la alerta activa, los sensores sin datos en
el tramo y las baterías bajo `bat_low`.

**Cómo sale:** desde 0.8.2 el modo normal (con BLE y web) no arma ningún texto.
Solo deja en la cola `/tg_out/` un registro mínimo en JSON, un archivo por mensaje:

| Mensaje | Qué guarda el registro |
|---|---|
| Resumen de las 7:00 o las 21:00 | la batería y la hora del último dato de cada sensor BLE asignado, `{"s": {id: [bat, ts]}}` |
| Alerta | `{"t", "since", "ext"}` |
| «Ya bajó» | `{"t", "since", "peak", "pts"}` |

El texto se arma en el modo envío por reinicio, sin BLE ni web (`alerts/render.py`):
lee la flash y toma de `/config.json` los nombres, los rangos plausibles y los
umbrales. Desde 0.8.1, **Telegram sale solo en ese modo**, donde hay ~56 KB libres.
En vivo, el montón de Python crecía en pleno envío y dejaba a ESP-IDF casi en 0.

- Si a la hora del envío hay mensajes en la cola, ese envío va por reinicio aunque
  `SYNC_MODE = "live"`: Apps Script y después Telegram, en la misma sesión TLS
  (gts + godaddy), como mucho `TG_PER_SEND` (3) mensajes.
- Sin mensajes en la cola, el envío en vivo queda solo para Apps Script.
- Con `SYNC_DRY_RUN = True` sale solo Telegram.

Una alerta o un «ya bajó» pide además un **envío urgente**, siempre por reinicio, que
solo manda la cola, como mucho uno cada `SYNC_URGENT_MIN_S` (15 min). Telegram se
salta si quedan menos de `TG_MIN_LEFT_S` (15 s) del tope del modo envío.

Un mensaje se borra de la cola solo con HTTP 200. Si falla, se reintenta en el
envío siguiente sin duplicarse, porque el nombre del archivo es la clave. Lo que
lleva más de 2 días en la cola se descarta.

**Activarlo:**

1. Con `TG_ENABLED = False` (así vienen la 0.8.0 y la 0.8.1), manda un resumen de prueba de las
   últimas 15 h:

   ```bash
   python tools/deploy.py tlstest --path tg --summary
   ```

   El modo normal solo marca el resumen de prueba. Corren los envíos en vivo de la
   prueba (con `getMe`, sin mandar mensajes). Al terminar, la tarjeta se reinicia
   en modo envío (`sr=tgtest`), que arma ahí el resumen y lo manda. `deploy.py` sigue el serial hasta `[sync] fin`. Llega «🧪 [PRUEBA]
   Últimas 15 h …» y el monitor dice `resumen de prueba por el modo envío
   (tgtest): ENVIADO ✓`.
2. Si llegó bien y se lee bien en el celular: `TG_ENABLED = True` en `config.py` y
   `python tools/deploy.py`.

## Cuotas y límites

- Volumen: 288 filas por día, en 24 envíos (uno por hora). Es muy poco para Apps
  Script; aun así, verifica las cuotas vigentes en
  <https://developers.google.com/apps-script/guides/services/quotas> (cambian con el
  tiempo y dependen del tipo de cuenta).
- Hoja de cálculo: Google limita el número de celdas por archivo (10 millones al
  escribir esto). Con 9 canales son ~19 columnas × 8.900 filas/mes ≈ 170.000
  celdas/mes, o sea varios años. Si algún día se acerca, se crea una hoja nueva y se
  cambia la URL.
