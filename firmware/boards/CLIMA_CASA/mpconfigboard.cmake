# Clima Casa: ESP32-WROOM-32D sin PSRAM, 16 MB de flash, MicroPython 1.23.0
# (ESP-IDF 5.0.4) con device/lib, app y appboot congelados (ver manifest.py).
set(SDKCONFIG_DEFAULTS
    boards/sdkconfig.base
    ${SDKCONFIG_IDF_VERSION_SPECIFIC}
    boards/sdkconfig.ble
    ${MICROPY_BOARD_DIR}/sdkconfig.board
)

set(MICROPY_FROZEN_MANIFEST ${MICROPY_BOARD_DIR}/manifest.py)
