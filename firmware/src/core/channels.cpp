#include "channels.h"

#include <string.h>

namespace cc {

namespace {

struct Def {
  const char* id;
  const char* name;
  ChannelKind kind;
  const char* mac;  // BLE: "A4:C1:38:xx:xx:xx" tras flashear pvvx; "" = sin asignar
  uint8_t rtd_index;
};

// ⚠ Completar las MAC después de flashear cada LYWSD03MMC con pvvx.
// Mientras estén vacías, los sensores aparecen en /api/latest bajo
// "unassigned" con su MAC, para copiarla aquí.
constexpr Def kDefaults[] = {
    {"hab_bebe",        "Habitación bebé",             ChannelKind::Ble, "", 0},
    {"hab_culata_aire", "Habitación (junto a culata)", ChannelKind::Ble, "", 0},
    {"sala",            "Sala",                        ChannelKind::Ble, "", 0},
    {"hab_2",           "Habitación 2",                ChannelKind::Ble, "", 0},
    {"fachada",         "Junto a fachada frente",      ChannelKind::Ble, "", 0},
    {"cielo_falso",     "Sobre cielo falso",           ChannelKind::Ble, "", 0},
    {"cocina",          "Cocina / pasillo",            ChannelKind::Ble, "", 0},
    {"rtd_culata",      "Superficie culata",           ChannelKind::Rtd, "", 0},
    {"rtd_exterior",    "Exterior sombra",             ChannelKind::Rtd, "", 1},
};
static_assert(sizeof(kDefaults) / sizeof(kDefaults[0]) == cfg::kChannels,
              "kDefaults debe tener cfg::kChannels entradas");

}  // namespace

void Channels::loadDefaults() {
  count_ = 0;
  for (const Def& d : kDefaults) {
    Channel& c = items_[count_++];
    c = Channel{};
    c.id = d.id;
    c.name = d.name;
    c.kind = d.kind;
    c.rtd_index = d.rtd_index;
    if (d.kind == ChannelKind::Ble && d.mac[0] != '\0') {
      MacAddr::parse(d.mac, c.mac);  // si es inválida queda en cero (sin asignar)
    }
  }
}

int Channels::indexOf(const char* id) const {
  if (id == nullptr) return -1;
  for (size_t i = 0; i < count_; ++i) {
    if (strcmp(items_[i].id, id) == 0) return static_cast<int>(i);
  }
  return -1;
}

int Channels::indexOfMac(const MacAddr& mac) const {
  if (mac.isZero()) return -1;
  for (size_t i = 0; i < count_; ++i) {
    if (items_[i].kind == ChannelKind::Ble && items_[i].mac == mac) return static_cast<int>(i);
  }
  return -1;
}

}  // namespace cc
