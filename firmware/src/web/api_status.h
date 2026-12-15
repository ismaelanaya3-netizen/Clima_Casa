// api_status.h — GET /api/status: diagnóstico del gateway.
//
// {
//   "fw": "0.2.0", "uptime_s": 1234,
//   "reset": {"hw": "power_on", "app": "none", "boots": 0, "unexpected": false},
//   "heap": {"free": 151234, "min": 120456, "largest": 98304},
//   "wifi": {"state": "connected", "ip": "192.168.1.50", "rssi": -61, "reconnects": 0},
//   "time": {"valid": true, "now": 1765684800, "last_sync": 1765684700, "syncs": 3},
//   "ble": {"scanning": true, "adverts": …, "bthome": …, "packets": …, "duplicates": …,
//           "encrypted": 0, "invalid": 0, "partial": 0},
//   "sensors": [{"mac": "A4:C1:38:…", "channel": "hab_bebe", "rssi": -70,
//                "last_rx_s": 4, "packets": 120, "adverts": 480, "bat": 92,
//                "voltage": 2.95}],
//   "rtd": [{"id": "rtd_culata", "health": "ok", "t": 27.5, "r": 110.7, "raw": 8436,
//            "fault": 0, "config": 16, "reads": 10, "faults": 0, "spi_errors": 0,
//            "out_of_range": 0}],
//   "events": [{"up": 12, "ts": 0, "lvl": "I", "msg": "[wifi] conectado…"}]
// }
//
// El heap se lee en el momento de la petición; "min" es el mínimo histórico
// desde el arranque (heap_caps_get_minimum_free_size).
#pragma once

#include <Print.h>

#include "core/channels.h"

namespace cc::web {

void writeStatusJson(const Channels& channels, Print& out);

}  // namespace cc::web
