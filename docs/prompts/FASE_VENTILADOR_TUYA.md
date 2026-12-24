# Prompt — Control del ventilador de la cuna con enchufe Tuya (tinytuya)

> Para Claude Code ejecutándose **en el PC de Ismael**, administrando la tableta
> **por SSH** (`ssh ismael@192.168.1.16`), igual que en `FASE_SERVIDOR_TABLETA.md`.
> **Antes de escribir código:** lee este documento, el `README.md` y
> `docs/prompts/FASE_SERVIDOR_TABLETA.md`; identifica los archivos afectados y
> propón un plan de cambios. Espera mi aprobación antes de crear o modificar archivos.
> Responde en español.

## 1. Contexto

- El ventilador de la habitación de la cuna va conectado a un **enchufe
  inteligente Eightree ET01** (Tuya / Smart Life, 2,4 GHz, 15 A, 120 V;
  FCC ID 2A670-ET01; modelo interno "ET01-锐炜T112B-8720").
- Antes lo controlaba una rutina de Alexa con el sensor de temperatura de Alexa,
  pero ese sensor ya no está en la habitación.
- La temperatura de la cuna sale ahora de la placa **Clima Casa** (ESP32):
  `GET http://192.168.1.6/api/latest`, canal **`hab_principal`**
  (usar `t`, y respetar `ok`, `age_s` y `confirming`).
- La placa está en `SYNC_MODE = "reboot"`: una vez por hora (y en los
  resúmenes de Telegram) se reinicia ~10–15 s y **`/api/latest` no responde**
  en ese lapso. El servicio debe tolerarlo sin cambiar el estado del enchufe.
- Objetivo: **control local con `tinytuya`**, sin flashear el enchufe y sin
  depender de la nube de Tuya para la operación diaria. (Flashear con
  OpenBeken queda descartado por ahora: requiere abrir el enchufe y soldar.)

## 2. Lo que necesito

### 2.1 Guía para Ismael (obtener credenciales locales)

Paso a paso, en español:

1. Crear la cuenta en la plataforma de desarrolladores de Tuya (iot.tuya.com),
   crear el proyecto cloud con el centro de datos correcto para Colombia
   (cuenta Smart Life de América) y vincular la app Smart Life.
2. Instalar `tinytuya` en la tableta (en un venv dentro de la carpeta del
   servicio) y correr `python -m tinytuya wizard` para obtener **device id,
   local key, IP y versión de protocolo** del ET01.
3. Cómo reservar la IP del enchufe en el router.
4. Qué hacer si la local key cambia (por ejemplo, si se vuelve a emparejar el
   enchufe en la app).

### 2.2 Servicio en Python — `server/fan_control/`

Modular (archivos pequeños, < ~400 líneas cada uno), comentarios y logs en español:

- Cada **60 s** lee `/api/latest` y decide.
- **Prende** si la cuna ≥ **29,5 °C**; **apaga** si ≤ **28,5 °C** (histéresis).
  Umbrales en el archivo de configuración.
- **Tiempo mínimo** encendido y apagado de **10 min** para no ciclar.
- **Dato no confiable** (`age_s` > 10 min, `confirming`, `ok: false`, sin
  respuesta de la placa, o la placa reiniciándose): **no cambia el estado** y
  lo registra. Si la placa no responde por más de 30 min, un aviso en el log.
- **Override manual:** si Ismael prende o apaga el enchufe a mano (app o
  botón), el servicio lo detecta y respeta esa decisión durante **60 min**
  antes de volver a automático.
- **Horario opcional** en el que no actúa (desactivado por defecto).
- **Modo prueba (dry-run):** solo registra qué haría, sin tocar el enchufe.
  Debe ser el modo por defecto la primera vez.
- **Log rotativo** con cada decisión: hora, temperatura, estado del enchufe,
  acción y motivo.
- Reintentos con espera si el enchufe no responde; nunca bloquear el ciclo.

### 2.3 Configuración y secretos

- La configuración con la **local key** va en un archivo **fuera de git**
  (añadirlo a `.gitignore`), con un ejemplo sin secretos en el repo
  (`config.example.*`).
- No escribir la local key en logs ni en la salida de los comandos.

### 2.4 Despliegue en la tableta

- Unidad **systemd** para que arranque sola con la tableta y se reinicie si
  falla (usuario sin privilegios, coherente con `server/deploy/tableta/`).
- Comandos para ver el estado, el log y cambiar entre dry-run y real.
- Considerar el firewall ya configurado en la tableta (`nftables.conf`): el
  servicio solo hace conexiones salientes a la LAN (placa y enchufe).

### 2.5 Herramienta de prueba manual

Un comando para: leer el estado del enchufe, prenderlo, apagarlo y mostrar la
lectura actual de la cuna, para validar todo antes de activar el modo real.

### 2.6 Pruebas

Pruebas unitarias de la lógica de decisión (histéresis, tiempos mínimos,
datos no confiables, override manual) sin hardware, con la placa y el enchufe
simulados.

## 3. Entregable del plan

Antes de escribir código, dime:

1. La lista de archivos que vas a crear o modificar.
2. Las fases (guía → herramienta manual → servicio en dry-run → modo real).
3. Riesgos o dudas (por ejemplo, la versión de protocolo del ET01 o cómo
   detectar el override manual con tinytuya).
