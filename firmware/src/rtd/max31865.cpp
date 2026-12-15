#include "max31865.h"

#include <Arduino.h>

namespace cc {

namespace {

// Registros (lectura = dirección; escritura = dirección | 0x80).
constexpr uint8_t kRegConfig  = 0x00;
constexpr uint8_t kRegRtdMsb  = 0x01;
constexpr uint8_t kRegHighMsb = 0x03;
constexpr uint8_t kRegLowMsb  = 0x05;
constexpr uint8_t kRegFault   = 0x07;

// Bits de configuración.
constexpr uint8_t kCfgBias     = 0x80;
constexpr uint8_t kCfgOneShot  = 0x20;  // se borra solo al terminar
constexpr uint8_t kCfg3Wire    = 0x10;
constexpr uint8_t kCfgFaultClr = 0x02;  // se borra solo
constexpr uint8_t kCfg50Hz     = 0x01;
// Bits que el chip borra por su cuenta: no se comparan al verificar.
constexpr uint8_t kCfgSelfClearing = kCfgOneShot | kCfgFaultClr;

}  // namespace

Max31865::Max31865(uint8_t spi_bus, int8_t sck, int8_t miso, int8_t mosi, int8_t cs)
    : spi_(spi_bus), sck_(sck), miso_(miso), mosi_(mosi), cs_(cs) {}

bool Max31865::begin(uint8_t wires, bool filter_50hz, uint32_t spi_hz) {
  pinMode(cs_, OUTPUT);
  digitalWrite(cs_, HIGH);
  // SS = -1: el CS se maneja a mano (GPIO2 / GPIO5).
  spi_.begin(sck_, miso_, mosi_, -1);
  // El MAX31865 acepta modo 1 o 3; se usa el 1 (CPOL 0, CPHA 1).
  settings_ = SPISettings(spi_hz, MSBFIRST, SPI_MODE1);

  base_cfg_ = (wires == 3 ? kCfg3Wire : 0) | (filter_50hz ? kCfg50Hz : 0);

  // Umbrales de falla a sus extremos: las fallas por umbral no se usan (el
  // rango plausible se valida en software); quedan las de circuito abierto.
  writeReg8(kRegHighMsb, 0xFF);
  writeReg8(kRegHighMsb + 1, 0xFF);
  writeReg8(kRegLowMsb, 0x00);
  writeReg8(kRegLowMsb + 1, 0x00);
  clearFaults();
  return verifyConfig();
}

bool Max31865::verifyConfig() {
  // Se compara sin el bias ni los bits que el chip borra solo.
  constexpr uint8_t kIgnore = kCfgSelfClearing | kCfgBias;
  last_cfg_read_ = readReg8(kRegConfig);
  if ((last_cfg_read_ & ~kIgnore) == base_cfg_) return true;
  writeReg8(kRegConfig, base_cfg_);
  last_cfg_read_ = readReg8(kRegConfig);
  return (last_cfg_read_ & ~kIgnore) == base_cfg_;
}

void Max31865::biasOn() { writeReg8(kRegConfig, base_cfg_ | kCfgBias); }

void Max31865::biasOff() { writeReg8(kRegConfig, base_cfg_); }

void Max31865::startOneShot() { writeReg8(kRegConfig, base_cfg_ | kCfgBias | kCfgOneShot); }

Max31865::ReadResult Max31865::readRtd(uint16_t& raw15) {
  const uint16_t a = readReg16(kRegRtdMsb);
  const uint16_t b = readReg16(kRegRtdMsb);
  if (a != b) return ReadResult::SpiMismatch;
  raw15 = a >> 1;
  return (a & 0x0001) ? ReadResult::Fault : ReadResult::Ok;
}

uint8_t Max31865::readFaultStatus() { return readReg8(kRegFault); }

void Max31865::clearFaults() { writeReg8(kRegConfig, base_cfg_ | kCfgFaultClr); }

uint8_t Max31865::readReg8(uint8_t reg) {
  spi_.beginTransaction(settings_);
  digitalWrite(cs_, LOW);
  spi_.transfer(reg & 0x7F);
  const uint8_t v = spi_.transfer(0xFF);
  digitalWrite(cs_, HIGH);
  spi_.endTransaction();
  return v;
}

uint16_t Max31865::readReg16(uint8_t reg) {
  spi_.beginTransaction(settings_);
  digitalWrite(cs_, LOW);
  spi_.transfer(reg & 0x7F);
  const uint8_t msb = spi_.transfer(0xFF);
  const uint8_t lsb = spi_.transfer(0xFF);
  digitalWrite(cs_, HIGH);
  spi_.endTransaction();
  return static_cast<uint16_t>((msb << 8) | lsb);
}

void Max31865::writeReg8(uint8_t reg, uint8_t value) {
  spi_.beginTransaction(settings_);
  digitalWrite(cs_, LOW);
  spi_.transfer(reg | 0x80);
  spi_.transfer(value);
  digitalWrite(cs_, HIGH);
  spi_.endTransaction();
}

}  // namespace cc
