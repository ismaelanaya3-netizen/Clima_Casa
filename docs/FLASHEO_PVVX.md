# Flasheo y configuración de los LYWSD03MMC con firmware pvvx

Fuente: README de [pvvx/ATC_MiThermometer](https://github.com/pvvx/ATC_MiThermometer)
(revisado el 2026-12-15). Los nombres exactos de algunos campos de la página de
configuración pueden variar entre versiones del firmware: si algo no coincide,
manda lo que dice la página de pvvx.

## Qué se necesita

- Chrome, Edge u Opera con Bluetooth (computador o Android). En Android, Windows y
  Linux hay que activar `chrome://flags/#enable-experimental-web-platform-features`
  y reiniciar el navegador.
- La página [TelinkMiFlasher.html](https://pvvx.github.io/ATC_MiThermometer/TelinkMiFlasher.html).
- Una etiqueta o cinta para marcar cada sensor con su canal.

## 1. Flashear (una vez por sensor, ~2–4 min cada uno)

1. Abrir TelinkMiFlasher y pulsar **Connect**. Elegir el dispositivo `LYWSD03MMC`.
2. Pulsar **Do Activation** (obtiene la llave del firmware original).
3. Pulsar **Custom Firmware ver x.x** (la página elige el archivo adecuado para la
   versión de hardware) y luego **Start Flashing**.
4. Al terminar, el sensor reinicia y se anuncia como `ATC_XXXXXX`.

Si la transferencia se interrumpe, el sensor conserva el firmware anterior: basta
con repetir.

## 2. Configurar para el gateway

Conectar de nuevo (ahora a `ATC_XXXXXX`), cambiar estos valores y pulsar
**Send Config**:

| Opción | Valor | Por qué |
|---|---|---|
| Advertising type | **BTHome v2** | Formato que decodifica el gateway (UUID 0xFCD2) |
| Cifrado / bindkey | **Sin cifrar** (sin bindkey) | El gateway descarta los paquetes cifrados |
| Intervalo de anuncio | **~10 s** | Suficiente para ventanas de 5 min; ahorra batería |
| Intervalo de medición | **1–2 min** (múltiplo del de anuncio) | La temperatura de una habitación cambia lento |
| Offsets de T/H | **0** | La calibración se hace en el gateway (ver CALIBRACION.md) |

No poner offsets en el sensor: si se corrigen en los dos lados, se corrige dos veces.

## 3. Anotar la MAC

El nombre `ATC_XXXXXX` lleva los 3 últimos bytes de la MAC. Los LYWSD03MMC
empiezan por `A4:C1:38`, así que `ATC_F02AED` → **`A4:C1:38:F0:2A:ED`**.

Otra forma: con el gateway encendido, abrir `http://<ip-del-gateway>/`. Los
sensores que todavía no tienen canal aparecen abajo, en **"Sensores sin asignar"**,
con su MAC y su temperatura. Para saber cuál es cuál, tomar un sensor en la mano
un minuto y ver cuál sube.

| Canal | Ubicación | MAC |
|---|---|---|
| `hab_principal` | Habitación principal, a la altura de la cuna (`BABY_ID`) | A4:C1:38:74:5A:BE |
| `hab_culata_aire` | Pegado al muro poniente | |
| `sala` | | A4:C1:38:2C:31:89 |
| `hab_bebe` | Libre: para cuando el bebé tenga su habitación (entonces `BABY_ID = "hab_bebe"`) | |
| `fachada` | Cerca del vidrio | |
| `cielo_falso` | Por el hueco de una lámpara | |
| `cocina` | Referencia | |

## 4. Asignar las MAC en el firmware

Las MAC se escriben en `device/config.py`, en la tupla `CHANNELS` (tercer campo), o,
desde la fase 4, en el dashboard (**Sensores sin asignar → Asignar**, o
**Configuración**), que las guarda en `/config.json`:

```python
("hab_principal", "Habitación principal (cuna)", "ble", "A4:C1:38:74:5A:BE"),
```

Desplegar con `python tools/deploy.py` (cerrar Thonny antes). El sensor pasa de
"sin asignar" a su tarjeta.
