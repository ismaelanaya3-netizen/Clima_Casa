# Preparación de la tableta (Fase T0)

Deja la NuVision (Debian 12) lista como servidor. `deploy/publicar.sh` copia todo
`server/` a la tableta; allí:

```sh
bash ~/clima_casa/release/current/deploy/tableta/setup_t0.sh verificar
```

| Paso | Qué hace |
|---|---|
| `base` | Actualiza el sistema e instala `curl`, `rsync`, `python3-venv`, `nftables` |
| `energia` | Sin suspensión; botón y tapa sin efecto; apagado limpio con batería agotada |
| `pantalla` | Apaga la pantalla tras 2 min sin uso (1 min en la pantalla de acceso). Reiniciar después |
| `arranque` | Consola silenciosa; quita de `fstab` la microSD falsa |
| `tailscale` | Instala Tailscale; después, `sudo tailscale up` y abrir el enlace |
| `serve` | Dashboard en `https://nuvision.tail7dde65.ts.net`, solo dentro de Tailscale. La primera vez hay que habilitar Serve en el enlace que muestra (no Funnel). Quitar: `sudo tailscale serve --https=443 off` |
| `seguridad` | SSH solo con llave y firewall. **Se revierte solo a los 180 s** |
| `confirmar` | Hace permanente `seguridad`; ejecutarlo desde una conexión SSH nueva |
| `verificar` | Muestra el estado de todo; no cambia nada |

`energia` y `pantalla` necesitan la sesión de Xfce abierta. Los originales modificados quedan
al lado con el sufijo `.antes-clima`.

El firewall admite los puertos 22 y 8000 solo desde `192.168.1.0/24`, IPv6 de
enlace local y Tailscale. Si cambia la red local, ajustar `conf/nftables.conf`.

La batería se lee con `python3 ~/clima_casa/release/current/app/collectors/power.py`
(JSON; un dato que falta sale como `null`).

La tableta tiene un `/usr/sbin/policy-rc.d` que impide que los servicios
arranquen al instalar paquetes: hay que arrancarlos con `systemctl`.
