#include "time_util.h"

#include <stdio.h>

#include "app_config.h"

namespace cc::timeutil {

bool isValidEpoch(uint32_t epoch) { return epoch >= cfg::kTimeValidAfterEpoch; }

uint32_t windowStart(uint32_t epoch, uint32_t window_s) {
  if (window_s == 0) return epoch;
  return epoch - (epoch % window_s);
}

// Conversión días → fecha civil (algoritmo "civil_from_days" de H. Hinnant,
// válido para todo el rango proléptico gregoriano).
static void civilFromDays(int64_t z, int16_t& y, uint8_t& m, uint8_t& d) {
  z += 719468;
  const int64_t era = (z >= 0 ? z : z - 146096) / 146097;
  const uint32_t doe = static_cast<uint32_t>(z - era * 146097);
  const uint32_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
  const int64_t yy = static_cast<int64_t>(yoe) + era * 400;
  const uint32_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
  const uint32_t mp = (5 * doy + 2) / 153;
  d = static_cast<uint8_t>(doy - (153 * mp + 2) / 5 + 1);
  m = static_cast<uint8_t>(mp < 10 ? mp + 3 : mp - 9);
  y = static_cast<int16_t>(yy + (m <= 2 ? 1 : 0));
}

Civil toCivil(int64_t epoch, int32_t offset_s) {
  const int64_t t = epoch + offset_s;
  int64_t days = t / 86400;
  int64_t secs = t % 86400;
  if (secs < 0) {
    secs += 86400;
    days -= 1;
  }
  Civil c{};
  civilFromDays(days, c.year, c.month, c.day);
  c.hour = static_cast<uint8_t>(secs / 3600);
  c.minute = static_cast<uint8_t>((secs % 3600) / 60);
  c.second = static_cast<uint8_t>(secs % 60);
  return c;
}

uint32_t yyyymmdd(int64_t epoch, int32_t offset_s) {
  const Civil c = toCivil(epoch, offset_s);
  return static_cast<uint32_t>(c.year) * 10000u + c.month * 100u + c.day;
}

size_t formatIso(char* out, size_t out_len, int64_t epoch, int32_t offset_s) {
  constexpr size_t kNeeded = 26;  // "AAAA-MM-DDTHH:MM:SS-05:00" + '\0'
  if (out == nullptr || out_len < kNeeded) return 0;
  const Civil c = toCivil(epoch, offset_s);
  int n = snprintf(out, out_len, "%04d-%02u-%02uT%02u:%02u:%02u", c.year, c.month, c.day,
                   c.hour, c.minute, c.second);
  if (n < 0) return 0;
  if (offset_s == 0) {
    n += snprintf(out + n, out_len - n, "Z");
  } else {
    const char sign = offset_s < 0 ? '-' : '+';
    const int32_t a = offset_s < 0 ? -offset_s : offset_s;
    n += snprintf(out + n, out_len - n, "%c%02ld:%02ld", sign, static_cast<long>(a / 3600),
                  static_cast<long>((a % 3600) / 60));
  }
  return static_cast<size_t>(n);
}

}  // namespace cc::timeutil
