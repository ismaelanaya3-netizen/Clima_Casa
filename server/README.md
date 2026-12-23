# Servidor Clima Casa (tableta)

Complementa al gateway ESP32: guarda el historial completo, agrega el pronóstico
de Medellín (Open-Meteo) y entrega todo en un solo JSON y un dashboard. El ESP32
sigue siendo la fuente de los sensores y quien envía a Telegram.

- Red local: `http://nuvision:8000` (o `http://nuvision.local:8000`)
- Tailscale: `https://nuvision.tail7dde65.ts.net` (Tailscale Serve) o
  `http://nuvision:8000`, desde un equipo con sesión en la misma cuenta

## API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/api/clima` | v1: `{v, ts, gateway: {ok, age_s, channels, delta_ext}, forecast: {fetched_at, age_s, now, hourly, daily}, tablet: {bat_v, bat_pct, charging, plugged}}` |
| GET | `/api/latest` | Mismo formato v1 del ESP32, sin consultarlo |
| GET | `/api/channels` | Copia del `/api/channels` del ESP32 (nombres, umbrales) |
| GET | `/api/history?ch=&from=&to=&step=` | Mismo formato del ESP32, con todo el historial. `channel` = `ch` |
| GET | `/api/status` | Último sondeo, pronóstico, base de datos, batería, RAM |
| GET | `/health` | `ok` |

- **Contrato:** se pueden agregar campos; quitar o renombrar obliga a subir `v`.
  Un dato que falta va como `null`, nunca como 0.
- `gateway.ok` dice si respondió el **último** sondeo; `gateway.age_s`, hace cuánto
  fue la última respuesta. Con el ESP32 apagado quedan los últimos valores y cada
  canal pasa a `ok: false` a los 15 min.
- `/api/latest` suma a cada `age_s` el tiempo desde el sondeo (hasta ~60 s).
- `/api/history`: `step` en segundos, múltiplo de 300 (3600 = 1 h, 86400 = 1 día
  alineado a UTC). Más de 10 000 filas se recorta y la respuesta trae el `from` real.
- Sin datos todavía: `503` con `Retry-After`.

Detalle del formato común: [docs/API.md](../docs/API.md).

## Cómo funciona

- **ESP32:** `/api/latest` cada 60 s. Una petición a la vez, respetando `Retry-After`,
  porque la tarjeta solo atiende una.
- **Historial:** cada 5 min pide a `/api/history` lo que falta desde la última fila
  guardada. Así importa lo anterior y rellena los huecos si la tableta estuvo apagada.
- **Pronóstico:** cada 15 min; si falla, conserva el último.
- **SQLite** (`runtime/data/clima.db`, WAL): una escritura cada 5 min. Tras un corte de
  energía se puede perder la última, que se vuelve a pedir.

## Desplegar

Con los cambios en un commit, desde el PC (Git Bash):

```sh
bash server/deploy/publicar.sh
```

Copia `server/` a `~/clima_casa/release/<fecha>-<commit>/` y ejecuta `install.sh`, que
prepara el entorno, instala el servicio y comprueba `/health`. Si no responde, vuelve
solo a la versión anterior. Quedan las tres últimas.

```
~/clima_casa/
  release/<versión>/   código; «current» apunta a la activa
  runtime/             venv, config.toml y data/clima.db: no se tocan al publicar
```

| Para | En la tableta |
|---|---|
| Ver el estado | `systemctl status clima-server` |
| Ver los registros | `journalctl -u clima-server -n 50` |
| Cambiar la configuración | editar `~/clima_casa/runtime/config.toml` y `sudo systemctl restart clima-server` |
| Volver a otra versión | `bash ~/clima_casa/release/<versión>/deploy/install.sh` |

La preparación del sistema (energía, pantalla, firewall, Tailscale) está en
[deploy/tableta](deploy/tableta/README.md).

## Desarrollo

```sh
cd server
pip install -r requirements.txt pytest
cp config.example.toml config.toml
python -m app.main
python -m pytest tests
```

Las pruebas simulan el ESP32 y Open-Meteo: no usan la red. Un segundo servidor
consultando al ESP32 real le quita turnos al de la tableta: no dejarlo encendido.

Chart.js 4.4.1, chartjs-plugin-zoom 2.0.1 y Hammer.js (licencia MIT) están en
`app/web/static/vendor/`: el dashboard funciona sin internet.
