#include "latest.h"

namespace cc {

namespace {

uint32_t ageS(uint32_t now_ms, uint32_t then_ms) { return (now_ms - then_ms) / 1000u; }

int16_t addOffsetT(int16_t v, int16_t off) {
  const int32_t r = static_cast<int32_t>(v) + off;
  if (r > INT16_MAX) return INT16_MAX;
  if (r < INT16_MIN) return INT16_MIN;
  return static_cast<int16_t>(r);
}

uint16_t addOffsetH(uint16_t v, int16_t off) {
  const int32_t r = static_cast<int32_t>(v) + off;
  if (r < 0) return 0;
  if (r > 10000) return 10000;
  return static_cast<uint16_t>(r);
}

void fillBle(const Channel& c, const SensorState& s, uint32_t now_ms, LatestChannel& o) {
  o.has_rssi = true;
  o.rssi = s.rssi;
  o.has_bat = s.has_battery;
  o.bat = s.battery_pct;
  if (s.has_temp) {
    o.has_t = true;
    o.t_c100 = addOffsetT(s.temp_c100, c.t_offset_c100);
  }
  if (s.has_hum) {
    o.has_h = true;
    o.h_p100 = addOffsetH(s.hum_p100, c.h_offset_p100);
  }
  if (s.has_temp || s.has_hum) {
    o.has_age = true;
    o.age_s = ageS(now_ms, s.last_value_ms);
  }
}

void fillRtd(const Channel& c, const RtdSample& r, uint32_t now_ms, LatestChannel& o) {
  if (!r.valid) return;
  o.has_t = true;
  o.t_c100 = addOffsetT(r.temp_c100, c.t_offset_c100);
  o.has_age = true;
  o.age_s = ageS(now_ms, r.last_ms);
}

}  // namespace

void buildLatest(const Channels& channels, const SensorTable& sensors, const RtdSample* rtd,
                 uint32_t now_ms, LatestView& out) {
  out = LatestView{};
  out.ext_index = channels.indexOf(cfg::kExteriorChannelId);

  for (size_t i = 0; i < channels.size() && i < cfg::kChannels; ++i) {
    const Channel& c = channels.at(i);
    LatestChannel& o = out.ch[out.n_ch++];
    o.id = c.id;
    o.name = c.name;
    if (c.kind == ChannelKind::Ble) {
      if (const SensorState* s = c.mac.isZero() ? nullptr : sensors.find(c.mac)) {
        fillBle(c, *s, now_ms, o);
      }
    } else if (rtd != nullptr && c.rtd_index < cfg::kRtdChannels) {
      fillRtd(c, rtd[c.rtd_index], now_ms, o);
    }
    o.ok = o.has_t && o.has_age && o.age_s <= cfg::kSensorStaleS;
  }

  for (size_t i = 0; i < sensors.size(); ++i) {
    const SensorState& s = sensors.at(i);
    if (channels.indexOfMac(s.mac) >= 0) continue;
    if (out.n_un >= cfg::kMaxTrackedSensors) break;
    LatestUnassigned& u = out.un[out.n_un++];
    u.mac = s.mac;
    u.has_t = s.has_temp;
    u.t_c100 = s.temp_c100;
    u.has_h = s.has_hum;
    u.h_p100 = s.hum_p100;
    u.has_bat = s.has_battery;
    u.bat = s.battery_pct;
    u.rssi = s.rssi;
    u.age_s = ageS(now_ms, s.last_rx_ms);
  }
}

bool deltaExt(const LatestView& v, size_t i, int16_t& out_c100) {
  if (v.ext_index < 0 || i >= v.n_ch || static_cast<int>(i) == v.ext_index) return false;
  const LatestChannel& e = v.ch[v.ext_index];
  const LatestChannel& c = v.ch[i];
  if (!e.ok || !c.ok) return false;
  out_c100 = static_cast<int16_t>(c.t_c100 - e.t_c100);
  return true;
}

}  // namespace cc
