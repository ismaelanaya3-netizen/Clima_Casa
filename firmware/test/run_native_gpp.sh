#!/usr/bin/env bash
# Corre las pruebas nativas con g++ + Unity, sin PlatformIO.
# Los archivos fuente se leen de build_src_filter en [env:native] de
# platformio.ini, para no mantener la lista en dos lugares.
#
# Uso: cd firmware && ./test/run_native_gpp.sh [nombre_prueba]
set -euo pipefail

cd "$(dirname "$0")/.."
UNITY_DIR=test/.unity
BUILD_DIR=test/.build
UNITY_TAG=v2.6.0
AJSON_DIR=test/.unity/ArduinoJson
AJSON_TAG=v7.4.3   # misma versión que lib_deps

if [[ ! -f "$UNITY_DIR/src/unity.c" ]]; then
  echo "Descargando Unity $UNITY_TAG…"
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$UNITY_TAG" \
    https://github.com/ThrowTheSwitch/Unity.git "$UNITY_DIR"
fi

if [[ ! -f "$AJSON_DIR/src/ArduinoJson.h" ]]; then
  echo "Descargando ArduinoJson $AJSON_TAG…"
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$AJSON_TAG" \
    https://github.com/bblanchon/ArduinoJson.git "$AJSON_DIR"
fi

# Fuentes puras: líneas "+<…>" dentro de [env:native].
mapfile -t SRCS < <(awk '
  /^\[env:native\]/ {in_env=1; next}
  /^\[/ {in_env=0}
  in_env && match($0, /\+<[^>]+>/) {print "src/" substr($0, RSTART+2, RLENGTH-3)}
' platformio.ini)

mkdir -p "$BUILD_DIR"
gcc -std=c99 -O1 -c "$UNITY_DIR/src/unity.c" -o "$BUILD_DIR/unity.o"
fails=0
for dir in test/test_*/; do
  name=$(basename "$dir")
  [[ $# -gt 0 && "$name" != "$1" ]] && continue
  echo "== $name"
  g++ -std=c++17 -Wall -Wextra -Werror -O1 -g -DCC_NATIVE=1 \
    -Iinclude -Isrc -Itest/shims -I"$UNITY_DIR/src" -I"$AJSON_DIR/src" \
    "$dir"/*.cpp "${SRCS[@]}" "$BUILD_DIR/unity.o" \
    -o "$BUILD_DIR/$name"
  "$BUILD_DIR/$name" || fails=$((fails + 1))
done

if [[ $fails -ne 0 ]]; then
  echo "FALLARON $fails prueba(s)"
  exit 1
fi
echo "Todas las pruebas pasaron."
