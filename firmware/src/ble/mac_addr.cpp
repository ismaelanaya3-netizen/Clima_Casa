#include "mac_addr.h"

#include <stdio.h>

namespace cc {

namespace {
int hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}
}  // namespace

bool MacAddr::parse(const char* s, MacAddr& out) {
  if (s == nullptr) return false;
  MacAddr m;
  for (int i = 0; i < 6; ++i) {
    const int hi = hexVal(s[0]);
    const int lo = hi < 0 ? -1 : hexVal(s[1]);
    if (lo < 0) return false;
    m.b[i] = static_cast<uint8_t>((hi << 4) | lo);
    s += 2;
    if (i < 5) {
      if (*s != ':' && *s != '-') return false;
      ++s;
    }
  }
  if (*s != '\0') return false;
  out = m;
  return true;
}

MacAddr MacAddr::fromLittleEndian(const uint8_t* le) {
  MacAddr m;
  for (int i = 0; i < 6; ++i) m.b[i] = le[5 - i];
  return m;
}

void MacAddr::format(char* out, size_t out_len) const {
  if (out == nullptr || out_len == 0) return;
  snprintf(out, out_len, "%02X:%02X:%02X:%02X:%02X:%02X", b[0], b[1], b[2], b[3], b[4], b[5]);
}

}  // namespace cc
