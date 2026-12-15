// mac_addr.h — Dirección MAC de 6 bytes en orden de lectura humana
// (A4:C1:38:12:34:56 → {0xA4, 0xC1, 0x38, 0x12, 0x34, 0x56}). Lógica pura.
#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

namespace cc {

struct MacAddr {
  uint8_t b[6] = {0, 0, 0, 0, 0, 0};

  bool operator==(const MacAddr& o) const { return memcmp(b, o.b, 6) == 0; }
  bool operator!=(const MacAddr& o) const { return !(*this == o); }
  bool isZero() const {
    for (uint8_t x : b) if (x) return false;
    return true;
  }

  // Acepta "A4:C1:38:12:34:56" o "a4-c1-38-12-34-56". false si es inválida.
  static bool parse(const char* s, MacAddr& out);
  // Desde 6 bytes en orden inverso (little-endian), como los entrega NimBLE.
  static MacAddr fromLittleEndian(const uint8_t* le);
  // "A4:C1:38:12:34:56". out_len >= 18.
  void format(char* out, size_t out_len) const;
};

}  // namespace cc
