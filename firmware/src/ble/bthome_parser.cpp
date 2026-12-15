#include "bthome_parser.h"

namespace cc::bthome {

int objectLength(uint8_t id) {
  // Generado desde MEAS_TYPES de Bluetooth-Devices/bthome-ble (const.py),
  // commit 6dc1221 (2026-12-14). Agrupado por longitud del dato en bytes.
  switch (id) {
    case 0x00: case 0x01: case 0x09: case 0x0F: case 0x10: case 0x11: case 0x15: case 0x16:
    case 0x17: case 0x18: case 0x19: case 0x1A: case 0x1B: case 0x1C: case 0x1D: case 0x1E:
    case 0x1F: case 0x20: case 0x21: case 0x22: case 0x23: case 0x24: case 0x25: case 0x26:
    case 0x27: case 0x28: case 0x29: case 0x2A: case 0x2B: case 0x2C: case 0x2D: case 0x2E:
    case 0x2F: case 0x3A: case 0x46: case 0x57: case 0x58: case 0x59: case 0x60: case 0x64:
    case 0x65: case 0x67:
      return 1;
    case 0x02: case 0x03: case 0x06: case 0x07: case 0x08: case 0x0C: case 0x0D: case 0x0E:
    case 0x12: case 0x13: case 0x14: case 0x3C: case 0x3D: case 0x3F: case 0x40: case 0x41:
    case 0x43: case 0x44: case 0x45: case 0x47: case 0x48: case 0x49: case 0x4A: case 0x51:
    case 0x52: case 0x56: case 0x5A: case 0x5D: case 0x5E: case 0x5F: case 0x61: case 0x66:
    case 0xF0:
      return 2;
    case 0x04: case 0x05: case 0x0A: case 0x0B: case 0x42: case 0x4B: case 0xF2:
      return 3;
    case 0x3E: case 0x4C: case 0x4D: case 0x4E: case 0x4F: case 0x50: case 0x55: case 0x5B:
    case 0x5C: case 0x62: case 0x63: case 0xF1:
      return 4;
    case 0x3B: case 0x53: case 0x54:
      return kVariableLength;
    default:
      return kUnknownLength;
  }
}

namespace {

uint16_t u16le(const uint8_t* p) { return static_cast<uint16_t>(p[0] | (p[1] << 8)); }

// Guarda el valor del objeto si es uno de los que usamos. Si un objeto se
// repite en el paquete se conserva la primera aparición.
void store(uint8_t id, const uint8_t* p, Reading& r) {
  switch (id) {
    case 0x00:
      if (!r.has_packet_id) { r.has_packet_id = true; r.packet_id = p[0]; }
      break;
    case 0x01:
      if (!r.has_battery) { r.has_battery = true; r.battery_pct = p[0]; }
      break;
    case 0x02:
      if (!r.has_temp) { r.has_temp = true; r.temp_c100 = static_cast<int16_t>(u16le(p)); }
      break;
    case 0x03:
      if (!r.has_hum) { r.has_hum = true; r.hum_p100 = u16le(p); }
      break;
    case 0x0C:
      if (!r.has_voltage) { r.has_voltage = true; r.voltage_mv = u16le(p); }
      break;
    default:
      break;
  }
}

}  // namespace

Status parse(const uint8_t* data, size_t len, Reading& out) {
  out = Reading{};
  if (data == nullptr || len < 1) return Status::Empty;

  const uint8_t info = data[0];
  if (info & 0x01) return Status::Encrypted;
  if (((info >> 5) & 0x07) != 2) return Status::BadVersion;
  out.trigger_based = (info & 0x04) != 0;

  size_t pos = 1;
  while (pos < len) {
    const uint8_t id = data[pos];
    const int flen = objectLength(id);
    size_t data_start;
    size_t data_len;

    if (flen == kUnknownLength) return Status::UnknownObject;
    if (flen == kVariableLength) {
      if (pos + 1 >= len) return Status::Truncated;
      const uint8_t lb = data[pos + 1];
      data_start = pos + 2;
      // 0x3B (comando): 5 bits bajos = largo de argumentos, más 1 de opcode.
      data_len = (id == 0x3B) ? 1u + (lb & 0x1F) : lb;
    } else {
      data_start = pos + 1;
      data_len = static_cast<size_t>(flen);
    }

    if (data_start + data_len > len) return Status::Truncated;
    store(id, data + data_start, out);
    ++out.objects;
    pos = data_start + data_len;
  }
  return Status::Ok;
}

const char* statusName(Status s) {
  switch (s) {
    case Status::Ok:            return "ok";
    case Status::UnknownObject: return "unknown_object";
    case Status::Truncated:     return "truncated";
    case Status::Empty:         return "empty";
    case Status::BadVersion:    return "bad_version";
    case Status::Encrypted:     return "encrypted";
  }
  return "?";
}

}  // namespace cc::bthome
