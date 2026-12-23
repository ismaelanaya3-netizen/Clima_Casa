# Preparación de la tableta (Fase T0)

Deja la NuVision (Debian 12) lista como servidor. Desde el PC, en esta carpeta
(Git Bash):

```sh
tar cf - setup_t0.sh bateria.py conf | ssh ismael@192.168.1.16 \
  'mkdir -p ~/clima_casa/tableta && tar xf - -C ~/clima_casa/tableta'
ssh ismael@192.168.1.16 'bash ~/clima_casa/tableta/setup_t0.sh verificar'
```

| Paso | Qué hace |
|---|---|
| `base` | Actualiza el sistema e instala `curl`, `rsync`, `python3-venv`, `nftables` |
| `energia` | Sin suspensión; botón y tapa sin efecto; apagado limpio con batería agotada |
| `arranque` | Consola silenciosa; quita de `fstab` la microSD falsa |
| `tailscale` | Instala Tailscale; después, `sudo tailscale up` y abrir el enlace |
| `seguridad` | SSH solo con llave y firewall. **Se revierte solo a los 180 s** |
| `confirmar` | Hace permanente `seguridad`; ejecutarlo desde una conexión SSH nueva |
| `verificar` | Muestra el estado de todo; no cambia nada |

`energia` necesita la sesión de Xfce abierta. Los originales modificados quedan
al lado con el sufijo `.antes-clima`.

El firewall admite los puertos 22 y 8000 solo desde `192.168.1.0/24`, IPv6 de
enlace local y Tailscale. Si cambia la red local, ajustar `conf/nftables.conf`.

`bateria.py` imprime la batería en JSON; un dato que falta sale como `null`.

La tableta tiene un `/usr/sbin/policy-rc.d` que impide que los servicios
arranquen al instalar paquetes: hay que arrancarlos con `systemctl`.
