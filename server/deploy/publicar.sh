#!/usr/bin/env bash
# Desde el PC (Git Bash): copia server/ del último commit a la tableta y lo activa.
#   bash server/deploy/publicar.sh [usuario@equipo]
set -euo pipefail
HOST="${1:-ismael@192.168.1.16}"
cd "$(dirname "$0")/../.."
# En Windows, el ssh del sistema: usa las llaves de %USERPROFILE%\.ssh.
SSH=/c/Windows/System32/OpenSSH/ssh.exe
[ -x "$SSH" ] || SSH=ssh
if [ -n "$(git status --porcelain -- server)" ]; then
  echo "Hay cambios sin commit en server/: se publica solo lo que tiene commit."; exit 1
fi
VERSION="$(git log -1 --format=%cd-%h --date=format:%Y%m%d-%H%M -- server)"
DEST="clima_casa/release/$VERSION"
echo "Publicando $VERSION en $HOST"
# autocrlf=false: los archivos llegan con saltos de línea de Linux.
git -c core.autocrlf=false archive --format=tar HEAD:server |
  "$SSH" "$HOST" "mkdir -p $DEST && tar xf - -C $DEST && echo $VERSION > $DEST/VERSION"
"$SSH" "$HOST" "bash $DEST/deploy/install.sh"
