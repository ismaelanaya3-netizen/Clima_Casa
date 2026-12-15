// bthome_parser.h — Decodificador BTHome v2 sin cifrar (lógica pura, sin Arduino).
//
// Entrada: el "Service Data" del UUID 0xFCD2 SIN el UUID, es decir, empezando
// por el byte de información del dispositivo:
//
//   bit 0    cifrado (1 = cifrado → se descarta)
//   bit 2    envío por evento (trigger based)
//   bits 5-7 versión (debe ser 2)
//
// Siguen objetos [id][dato]. En BTHome v2 los objetos NO llevan longitud: se
// toma de una tabla por id (verificada contra el parser oficial bthome-ble).
// Excepción: 0x3B (comando), 0x53 (texto) y 0x54 (raw) llevan un byte de
// longitud. Ante un id desconocido se corta el paquete (no se puede saber
// cuánto avanzar) y se conservan los valores ya leídos.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace cc::bthome {

constexpr uint16_t kServiceUuid = 0xFCD2;

enum class Status : uint8_t {
  Ok,             // paquete completo
  UnknownObject,  // cortado en un id desconocido; lo anterior es válido
  Truncated,      // un objeto se sale del buffer; lo anterior es válido
  Empty,          // sin byte de información
  BadVersion,     // versión distinta de 2
  Encrypted,      // cifrado: se descarta completo
};

struct Reading {
  bool has_packet_id = false;
  uint8_t packet_id = 0;
  bool has_battery = false;
  uint8_t battery_pct = 0;
  bool has_temp = false;
  int16_t temp_c100 = 0;     // °C × 100
  bool has_hum = false;
  uint16_t hum_p100 = 0;     // % × 100
  bool has_voltage = false;
  uint16_t voltage_mv = 0;   // mV
  bool trigger_based = false;
  uint8_t objects = 0;       // objetos recorridos (usados o no)

  bool hasMeasurement() const { return has_temp || has_hum || has_battery || has_voltage; }
};

constexpr int kUnknownLength = -1;
constexpr int kVariableLength = 0;

// Longitud del dato de un objeto: >0 fija, kVariableLength (lleva byte de
// longitud) o kUnknownLength.
int objectLength(uint8_t id);

Status parse(const uint8_t* data, size_t len, Reading& out);

// true si el estado permite usar los valores leídos.
inline bool usable(Status s) {
  return s == Status::Ok || s == Status::UnknownObject || s == Status::Truncated;
}

const char* statusName(Status s);

}  // namespace cc::bthome
