// api_latest.h — Serialización de /api/latest.
//
// Formato v1 (estable: lo consume el canal Roku "Clima TV"). Se pueden AGREGAR
// campos; quitar o renombrar exige subir "v".
//
// {
//   "v": 1,
//   "ts": 1765684800,            // epoch UTC; null si aún no hay hora
//   "uptime_s": 1234,
//   "channels": [
//     {"id": "hab_bebe", "name": "Habitación bebé", "t": 27.84, "h": 61.2,
//      "bat": 92, "rssi": -71, "age_s": 45, "ok": true}, …
//   ],
//   "delta_ext": {"hab_bebe": 3.74},   // canal − exterior, solo canales ok
//   "unassigned": [                     // sensores BTHome sin canal asignado
//     {"mac": "A4:C1:38:12:34:56", "t": 25.1, "h": 58.0, "bat": 99,
//      "rssi": -80, "age_s": 3}
//   ]
// }
#pragma once

#include <Print.h>

#include "core/latest.h"

namespace cc::web {

// Escribe el JSON de la vista en out. ts = 0 → "ts": null.
void writeLatestJson(const LatestView& view, uint32_t ts, uint32_t uptime_s, Print& out);

}  // namespace cc::web
