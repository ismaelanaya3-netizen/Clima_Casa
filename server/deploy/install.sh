#!/usr/bin/env bash
# Activa ESTA versión en la tableta. Lo llama publicar.sh; también sirve para
# volver atrás: bash ~/clima_casa/release/<versión>/deploy/install.sh
set -euo pipefail
export LC_ALL=C
RELEASE="$(cd "$(dirname "$0")/.." && pwd -P)"
BASE="$HOME/clima_casa"
RUNTIME="$BASE/runtime"
CURRENT="$BASE/release/current"
UNIT=clima-server.service
KEEP=3
[ "$(dirname "$RELEASE")" = "$BASE/release" ] || { echo "Se ejecuta desde $BASE/release/<versión>"; exit 1; }

echo "== entorno"
mkdir -p "$RUNTIME/data"
[ -x "$RUNTIME/venv/bin/python" ] || python3 -m venv "$RUNTIME/venv"
if ! cmp -s "$RELEASE/requirements.txt" "$RUNTIME/requirements.txt"; then
  "$RUNTIME/venv/bin/pip" install -q --disable-pip-version-check -r "$RELEASE/requirements.txt"
  cp "$RELEASE/requirements.txt" "$RUNTIME/requirements.txt"
fi
"$RUNTIME/venv/bin/python" -m compileall -q "$RELEASE/app"

echo "== configuración"
[ -f "$RUNTIME/config.toml" ] || cp "$RELEASE/config.example.toml" "$RUNTIME/config.toml"
PORT=$(cd "$RELEASE" && CLIMA_CONFIG="$RUNTIME/config.toml" "$RUNTIME/venv/bin/python" -c \
  'from app.settings import load; print(load().port)')

activate() {
  ln -sfn "$1" "$CURRENT.new" && mv -T "$CURRENT.new" "$CURRENT"    # cambio atómico
  sudo install -m 644 "$1/deploy/$UNIT" "/etc/systemd/system/$UNIT"
  sudo systemctl daemon-reload
  sudo systemctl enable -q "$UNIT"
  sudo systemctl restart "$UNIT"
}
healthy() {
  for _ in $(seq 30); do
    curl -fs -m 2 "http://127.0.0.1:$PORT/health" >/dev/null && return 0
    sleep 1
  done
  return 1
}

echo "== servicio"
PREVIOUS="$(readlink -f "$CURRENT" 2>/dev/null || true)"
activate "$RELEASE"
if ! healthy; then
  echo "No responde en 30 s:"
  sudo journalctl -u "$UNIT" -n 20 --no-pager
  if [ -d "$PREVIOUS" ] && [ "$PREVIOUS" != "$RELEASE" ]; then
    echo "Vuelvo a $(basename "$PREVIOUS")"
    activate "$PREVIOUS"
  fi
  exit 1
fi
echo "Activa: $(basename "$RELEASE"), http://$(hostname):$PORT"

# Quedan la activa y las más recientes, para poder volver atrás.
ls -1dt "$BASE"/release/*/ | grep -v '/current/' | tail -n +$((KEEP + 1)) | while read -r old; do
  [ "$(readlink -f "$old")" = "$RELEASE" ] || rm -rf -- "$old"
done
