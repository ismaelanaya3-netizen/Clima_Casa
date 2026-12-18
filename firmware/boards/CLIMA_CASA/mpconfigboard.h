// Clima Casa — ESP32-WROOM-32D (16 MB, sin PSRAM).
//
// Montón de Python: se deja el de la 1.23 (56 KB iniciales que crecen solos,
// MICROPY_GC_SPLIT_HEAP_AUTO). Con el código congelado el montón vivo en reposo
// baja a ~40 KB: no debería crecer y ESP-IDF conserva esos ~56 KB.
#define MICROPY_HW_BOARD_NAME "Clima Casa (ESP32 16MB)"
#define MICROPY_HW_MCU_NAME "ESP32"
