#include "adv_parse.h"

namespace cc::adv {

bool findServiceData16(const uint8_t* adv, size_t adv_len, uint16_t uuid, const uint8_t** data,
                       size_t* len) {
  if (adv == nullptr || data == nullptr || len == nullptr) return false;
  size_t pos = 0;
  while (pos < adv_len) {
    const uint8_t ad_len = adv[pos];        // incluye el byte de tipo
    if (ad_len == 0) return false;          // relleno: fin de los datos útiles
    if (pos + 1 + ad_len > adv_len) return false;  // se sale del buffer
    const uint8_t type = adv[pos + 1];
    if (type == 0x16 && ad_len >= 3) {
      const uint16_t u = static_cast<uint16_t>(adv[pos + 2] | (adv[pos + 3] << 8));
      if (u == uuid) {
        *data = adv + pos + 4;
        *len = ad_len - 3u;
        return true;
      }
    }
    pos += 1u + ad_len;
  }
  return false;
}

}  // namespace cc::adv
