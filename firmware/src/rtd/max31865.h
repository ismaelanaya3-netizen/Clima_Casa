// max31865.h — Driver mínimo del MAX31865 sobre un bus SPI propio.
//
// Por qué propio y no Adafruit_MAX31865: esa librería fija el SPI en 1 MHz.
// En esta tarjeta SDI, SCLK y CS llegan al MAX31865 por diodos con pull-ups
// (flancos de subida lentos), así que se usa un reloj configurable más bajo
// (cfg::kRtdSpiHz) y se valida cada lectura leyendo el registro dos veces.
//
// Uso típico (one-shot, por sondeo porque DRDY no llega al ESP32):
//   biasOn(); esperar ~10 ms; startOneShot(); esperar ~65 ms; readRtd(); biasOff();
#pragma once

#include <SPI.h>
#include <stdint.h>

namespace cc {

class Max31865 {
 public:
  Max31865(uint8_t spi_bus, int8_t sck, int8_t miso, int8_t mosi, int8_t cs);

  // Configura el bus y el chip. Devuelve false si el registro de
  // configuración no se lee igual a lo escrito (sin chip, MISO pegado, etc.).
  bool begin(uint8_t wires, bool filter_50hz, uint32_t spi_hz);

  // Reescribe la configuración base si se perdió (p. ej. por un bajón de
  // alimentación). Devuelve false si sigue sin coincidir.
  bool verifyConfig();

  void biasOn();
  void biasOff();
  void startOneShot();  // requiere el bias encendido

  enum class ReadResult : uint8_t { Ok, Fault, SpiMismatch };
  // Lee el registro RTD dos veces; si difieren → SpiMismatch.
  // raw15 = valor de 15 bits; si el bit de falla está activo → Fault.
  ReadResult readRtd(uint16_t& raw15);

  uint8_t readFaultStatus();
  void clearFaults();

  uint8_t lastConfigRead() const { return last_cfg_read_; }

 private:
  uint8_t readReg8(uint8_t reg);
  uint16_t readReg16(uint8_t reg);
  void writeReg8(uint8_t reg, uint8_t value);

  SPIClass spi_;
  SPISettings settings_;
  int8_t sck_, miso_, mosi_, cs_;
  uint8_t base_cfg_ = 0;  // 3 hilos / filtro, sin bias
  uint8_t last_cfg_read_ = 0;
};

}  // namespace cc
