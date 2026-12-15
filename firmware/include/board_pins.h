// board_pins.h — ÚNICO lugar del proyecto con números de GPIO.
//
// Tarjeta: diseño propio (proyecto soiling), esquemático Soil_Dev_Ms.sch.
// MCU: ESP32-WROOM-32D, 4 MB de flash, sin PSRAM.
//
// Ningún otro archivo debe usar números de GPIO directamente: siempre las
// constantes de este archivo.
#pragma once

#include <stdint.h>

namespace pins {

// ---------------------------------------------------------------------------
// RTD #1 — "TEMP CLEAN" → canal rtd_culata. Bus HSPI.
// Bornera X7: A=FORCE+, B=RTDIN+, C=RTDIN-, D=FORCE-.
// ⚠ GPIO12 (MISO) es pin de arranque MTDI: si está en ALTO al encender, el
//   ESP32 configura la flash a 1,8 V y no arranca. Ver README (Precauciones).
// ⚠ GPIO2 (CS) debe estar en bajo o flotante para entrar en modo descarga.
// ---------------------------------------------------------------------------
constexpr int8_t RTD1_SCK  = 14;  // SCLK_5V   (HSPI CLK)
constexpr int8_t RTD1_MOSI = 13;  // SDI_5V    (HSPI MOSI)
constexpr int8_t RTD1_MISO = 12;  // SDO       (HSPI MISO) ⚠ arranque
constexpr int8_t RTD1_CS   = 2;   // CS_5V                ⚠ arranque

// ---------------------------------------------------------------------------
// RTD #2 — "TEMP DIRTY" → canal rtd_exterior. Bus VSPI.
// Bornera X6: A=FORCE+, B=RTDIN+, C=RTDIN-, D=FORCE-.
// GPIO5 es pin de arranque (alto por defecto): sin problema como CS.
// ---------------------------------------------------------------------------
constexpr int8_t RTD2_SCK  = 18;  // SCLK_5V_S (VSPI CLK)
constexpr int8_t RTD2_MOSI = 23;  // SDI_5V_S  (VSPI MOSI)
constexpr int8_t RTD2_MISO = 19;  // SDO_S     (VSPI MISO)
constexpr int8_t RTD2_CS   = 5;   // CS_5V_S

// DRDY / DRDY_S no llegan al ESP32: el MAX31865 se lee por sondeo.
constexpr int8_t RTD1_DRDY = -1;
constexpr int8_t RTD2_DRDY = -1;

// ---------------------------------------------------------------------------
// I2C — 2 × INA260 (CLEAN / DIRTY). Fase 1: driver deshabilitado.
// ---------------------------------------------------------------------------
constexpr int8_t I2C_SDA = 21;
constexpr int8_t I2C_SCL = 22;

// ---------------------------------------------------------------------------
// RS485 (MAX485). Reservado para la fase 2 (control de extractor por Modbus).
// ---------------------------------------------------------------------------
constexpr int8_t RS485_RO   = 16;  // RX del ESP32
constexpr int8_t RS485_DI   = 17;  // TX del ESP32
constexpr int8_t RS485_RE_DE = 4;  // Alto = transmitir

// RS232 (MAX3232) en SD3/SD2 = GPIO10/GPIO9: son pines de la flash interna
// del WROOM-32D. NO USAR. Se dejan documentados y en -1 a propósito.
constexpr int8_t RS232_TX = -1;  // físicamente GPIO10 — prohibido
constexpr int8_t RS232_RX = -1;  // físicamente GPIO9  — prohibido

// ---------------------------------------------------------------------------
// Varios
// ---------------------------------------------------------------------------
constexpr int8_t STATUS_LED = 15;      // Activo en alto (1 kΩ). Pin de arranque:
constexpr bool   STATUS_LED_ACTIVE_HIGH = true;  // emite logs del boot ROM.
constexpr int8_t SELECTOR   = 34;      // Solo entrada. POR CONFIRMAR (RS232/RS485)

// USB-serial CP2102 (autoreset DTR/RTS → EN/IO0): GPIO1 TXD0, GPIO3 RXD0.
// Los usa Serial; no se declaran aquí para no tocarlos por error.

// ---------------------------------------------------------------------------
// Libres
// E/S: 25, 26, 27, 32, 33 — p. ej. CS de microSD (en VSPI 18/19/23, del lado
//      del ESP32, antes de los diodos), relé de la fase 2.
// Solo entrada: 35, 36 (VP), 39 (VN).
// ---------------------------------------------------------------------------
constexpr int8_t FREE_IO[]    = {25, 26, 27, 32, 33};
constexpr int8_t FREE_INPUT[] = {35, 36, 39};

}  // namespace pins
