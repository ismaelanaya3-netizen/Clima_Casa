#!/bin/bash
# build.sh — Compila MicroPython 1.23.0 para la placa CLIMA_CASA (código congelado).
# Corre DENTRO de la imagen espressif/idf:v5.0.4 (ESP-IDF 5.0.4, el de la 1.23):
#   repo de Clima Casa montado en /clima, fuente de MicroPython en /mp (volumen
#   de Docker: se clona una vez y se reutiliza). Lo lanza tools/firmware.py build.
# Variables (las pone tools/firmware.py): CLIMA_FW_VERSION, CLIMA_COMMIT, CLIMA_DIRTY.
set -euo pipefail

MP_TAG=v1.23.0
SRC=/mp/micropython-1.23.0
REPO=/clima
BOARD_DIR=$REPO/firmware/boards/CLIMA_CASA
OUT=$REPO/firmware/out
GEN=$REPO/firmware/build/gen

git config --global --add safe.directory '*'
if [ ! -f "$SRC/.clima-ok" ]; then
    if [ ! -d "$SRC/.git" ]; then
        rm -rf "$SRC"
        git clone --depth 1 -b "$MP_TAG" https://github.com/micropython/micropython.git "$SRC"
    fi
    make -C "$SRC/ports/esp32" BOARD_DIR="$BOARD_DIR" submodules
    make -C "$SRC/mpy-cross" -j"$(nproc)"
    touch "$SRC/.clima-ok"
fi

# ESP-IDF busca el CSV de particiones en el directorio del proyecto (ports/esp32).
cp "$BOARD_DIR/partitions-clima-16MiB.csv" "$SRC/ports/esp32/"

mkdir -p "$GEN" "$OUT"
cat > "$GEN/clima_build.py" <<PY
# Generado por firmware/build.sh: versión del código congelado en este firmware.
FW_VERSION = "${CLIMA_FW_VERSION:-?}"
COMMIT = "${CLIMA_COMMIT:-?}"
DIRTY = ${CLIMA_DIRTY:-False}
DATE = "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
MICROPYTHON = "${MP_TAG#v}"
PY

cd "$SRC/ports/esp32"
# ESP-IDF solo aplica SDKCONFIG_DEFAULTS a opciones que aún no están en el
# sdkconfig del build: se regenera siempre para que un cambio en sdkconfig.board
# (p. ej. mbedTLS) no quede ignorado en silencio.
rm -f build-CLIMA_CASA/sdkconfig
make BOARD_DIR="$BOARD_DIR" -j"$(nproc)"
grep -E "MBEDTLS_DYNAMIC_BUFFER|MBEDTLS_SSL_KEEP_PEER|ESPTOOLPY_FLASHSIZE_16MB|COREDUMP_ENABLE_TO_FLASH" \
    build-CLIMA_CASA/sdkconfig

B=build-CLIMA_CASA
cp $B/firmware.bin "$OUT/clima-casa-firmware.bin"                 # va en 0x1000
cp $B/micropython.bin "$OUT/clima-casa-app.bin"                   # solo la app (0x10000)
cp $B/micropython.elf "$OUT/clima-casa.elf"                       # para leer un core dump
cp $B/partition_table/partition-table.bin "$OUT/"
cp $B/bootloader/bootloader.bin "$OUT/"
cp "$GEN/clima_build.py" "$OUT/"
cd "$OUT"
sha256sum clima-casa-firmware.bin clima-casa-app.bin > SHA256SUMS
stat -c "%n %s B" clima-casa-firmware.bin clima-casa-app.bin
cat SHA256SUMS
