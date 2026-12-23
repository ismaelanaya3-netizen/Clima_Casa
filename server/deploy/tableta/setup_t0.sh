#!/usr/bin/env bash
# Fase T0: prepara la tableta como servidor. Se ejecuta EN la tableta, como
# usuario normal con sudo. Cada paso se puede repetir sin daño.
set -euo pipefail
export LC_ALL=C PATH="$PATH:/usr/sbin:/sbin"
cd "$(dirname "$0")"
ROLLBACK_S=180

install_conf() { sudo install -D -m 644 -o root -g root "conf/$1" "$2"; }
# Respaldo único: no pisa el original si el paso se repite.
backup() { [ -e "$1.antes-clima" ] || sudo cp -a "$1" "$1.antes-clima"; }

paso_base() {
  sudo apt-get update
  sudo DEBIAN_FRONTEND=noninteractive apt-get -y upgrade
  sudo DEBIAN_FRONTEND=noninteractive apt-get -y install curl rsync python3-venv nftables
}

paso_energia() {
  sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
  install_conf logind-clima.conf /etc/systemd/logind.conf.d/clima.conf
  sudo systemctl kill -s HUP systemd-logind   # relee la configuración sin cerrar sesiones
  # Con el escritorio abierto manda Xfce: botón sin acción, tapa para logind.
  export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"
  local p=/xfce4-power-manager
  xfconf-query -c xfce4-power-manager -p $p/power-button-action -n -t uint -s 0
  xfconf-query -c xfce4-power-manager -p $p/logind-handle-lid-switch -n -t bool -s true
  # Batería agotada: apagado limpio (la hibernación está enmascarada).
  backup /etc/UPower/UPower.conf
  sudo sed -i 's/^CriticalPowerAction=.*/CriticalPowerAction=PowerOff/' /etc/UPower/UPower.conf
  sudo systemctl restart upower
}

# Apaga la pantalla a los 2 min sin uso: consume lo que la batería necesita.
paso_pantalla() {
  export DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus"
  local p=/xfce4-power-manager origen
  xfconf-query -c xfce4-power-manager -p $p/dpms-enabled -n -t bool -s true
  for origen in ac battery; do
    xfconf-query -c xfce4-power-manager -p $p/dpms-on-$origen-sleep -n -t uint -s 0   # directo a apagada
    xfconf-query -c xfce4-power-manager -p $p/dpms-on-$origen-off -n -t uint -s 2
  done
  sleep 2
  DISPLAY=:0 xset q | grep -A2 'DPMS (Energy'
  # Al apagarse se bloquea la sesión y aparece la pantalla de acceso, con tiempos propios.
  install_conf lightdm-pantalla.conf /etc/lightdm/lightdm.conf.d/50-clima-pantalla.conf
  echo "La pantalla de acceso toma el cambio en el próximo reinicio."
}

paso_arranque() {
  install_conf 20-quiet.conf /etc/sysctl.d/20-quiet.conf
  sudo sysctl -p /etc/sysctl.d/20-quiet.conf
  # La microSD «datos» era falsa y ya no está: hacía esperar 90 s al arrancar.
  backup /etc/fstab
  sudo sed -i 's/^LABEL=datos/#&/' /etc/fstab
  sudo systemctl daemon-reload
  findmnt --verify || true
}

paso_tailscale() {
  local url=https://pkgs.tailscale.com/stable/debian/bookworm
  curl -fsSL "$url.noarmor.gpg" | sudo tee /usr/share/keyrings/tailscale-archive-keyring.gpg >/dev/null
  curl -fsSL "$url.tailscale-keyring.list" | sudo tee /etc/apt/sources.list.d/tailscale.list >/dev/null
  sudo apt-get update
  sudo DEBIAN_FRONTEND=noninteractive apt-get -y install tailscale
  sudo systemctl enable --now tailscaled
  echo "Falta autorizar: sudo tailscale up"
}

# Dashboard por HTTPS y sin puerto, solo para los equipos de la cuenta de
# Tailscale (no es Funnel: no lo publica en internet). Se conserva al reiniciar.
paso_serve() {
  # Si Serve no está habilitado, el comando muestra el enlace y se queda esperando.
  sudo timeout 30 tailscale serve --bg 8000 ||
    { echo "Si aparece un enlace, habilita ahí Serve (no Funnel) y repite."; exit 1; }
}

# Aplica firewall y SSH solo con llave. Se revierte solo a los ROLLBACK_S
# segundos si no se ejecuta «confirmar» desde una conexión SSH NUEVA.
paso_seguridad() {
  [ -s "$HOME/.ssh/authorized_keys" ] || { echo "No hay llave en authorized_keys: no sigo"; exit 1; }
  sudo nft -c -f conf/nftables.conf
  sudo systemctl stop clima-rollback.timer 2>/dev/null || true
  sudo systemd-run --unit=clima-rollback --on-active=$ROLLBACK_S /bin/sh -c \
    'nft delete table inet clima; rm -f /etc/ssh/sshd_config.d/10-solo-llave.conf; systemctl reload ssh'
  install_conf 10-solo-llave.conf /etc/ssh/sshd_config.d/10-solo-llave.conf
  sudo sshd -t
  sudo systemctl reload ssh
  sudo nft -f conf/nftables.conf
  echo "Aplicado. Se revierte en $ROLLBACK_S s sin «setup_t0.sh confirmar»."
}

paso_confirmar() {
  sudo nft list table inet clima >/dev/null   # si ya se revirtió, falla aquí
  sudo systemctl stop clima-rollback.timer
  backup /etc/nftables.conf
  install_conf nftables.conf /etc/nftables.conf
  sudo systemctl enable nftables
  echo "Firewall permanente."
}

paso_verificar() {
  echo "- suspensión: $(systemctl is-enabled sleep.target suspend.target hibernate.target hybrid-sleep.target 2>/dev/null | xargs)"
  echo "- hora: $(timedatectl show -p Timezone -p NTPSynchronized --value | xargs)"
  echo "- printk: $(sysctl -n kernel.printk | xargs)"
  echo "- UPower: $(grep ^CriticalPowerAction /etc/UPower/UPower.conf)"
  echo "- fstab: $(grep 'LABEL=datos' /etc/fstab || echo 'sin datos')"
  echo "- swap: $(swapon --show=NAME,SIZE,USED --noheadings | xargs)"
  echo "- batería: $(python3 ../../app/collectors/power.py || true)"
  echo "- tailscale: $(tailscale ip -4 2>&1 | head -1)"
  echo "- serve: $(sudo tailscale serve status 2>&1 | head -1)"
  echo "- ssh: $(sudo sshd -T | grep ^passwordauthentication)"
  echo "- firewall: $(sudo nft list table inet clima >/dev/null 2>&1 && echo activo || echo inactivo)"
  echo "- inhibidores:"; systemd-inhibit --list --no-pager
  echo "- servicios fallidos:"; systemctl --failed --no-pager --no-legend
}

case "${1:-}" in
  base|energia|pantalla|arranque|tailscale|serve|seguridad|confirmar|verificar) "paso_$1" ;;
  *) echo "Uso: $0 base|energia|pantalla|arranque|tailscale|serve|seguridad|confirmar|verificar"; exit 2 ;;
esac
