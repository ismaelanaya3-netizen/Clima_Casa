// Prueba del formato de /api/latest (contrato con el canal Roku, "v": 1).
#include <ArduinoJson.h>
#include <Print.h>
#include <unity.h>

#include "web/api_latest.h"

using namespace cc;

void setUp() {}
void tearDown() {}

static JsonDocument render(const LatestView& v, uint32_t ts) {
  StringPrint out;
  web::writeLatestJson(v, ts, 77, out);
  JsonDocument doc;
  TEST_ASSERT_TRUE(deserializeJson(doc, out.s) == DeserializationError::Ok);
  return doc;
}

static void test_shape_and_values() {
  Channels ch;
  ch.loadDefaults();
  ch.at(0).mac.b[5] = 1;
  ch.at(0).mac.b[0] = 0xA4;
  SensorTable st;
  bthome::Reading r;
  r.has_temp = true; r.temp_c100 = 2784;
  r.has_hum = true; r.hum_p100 = 6123;
  r.has_battery = true; r.battery_pct = 92;
  st.update(ch.at(0).mac, -71, r, 1000);
  MacAddr other;
  MacAddr::parse("A4:C1:38:12:34:56", other);
  st.update(other, -80, r, 2000);
  RtdSample rtd[cfg::kRtdChannels];
  rtd[1].valid = true; rtd[1].temp_c100 = 2410; rtd[1].last_ms = 3000;

  LatestView v;
  buildLatest(ch, st, rtd, 46000, v);
  JsonDocument d = render(v, 1765684800);

  TEST_ASSERT_EQUAL_INT(1, d["v"].as<int>());
  TEST_ASSERT_EQUAL_UINT32(1765684800, d["ts"].as<uint32_t>());
  TEST_ASSERT_EQUAL_UINT32(77, d["uptime_s"].as<uint32_t>());

  JsonArray chans = d["channels"];
  TEST_ASSERT_EQUAL_UINT32(cfg::kChannels, chans.size());
  JsonObject bebe = chans[0];
  TEST_ASSERT_EQUAL_STRING("hab_bebe", bebe["id"]);
  TEST_ASSERT_EQUAL_STRING("Habitación bebé", bebe["name"]);
  TEST_ASSERT_EQUAL_FLOAT(27.84f, bebe["t"].as<float>());
  TEST_ASSERT_EQUAL_FLOAT(61.2f, bebe["h"].as<float>());
  TEST_ASSERT_EQUAL_INT(92, bebe["bat"].as<int>());
  TEST_ASSERT_EQUAL_INT(-71, bebe["rssi"].as<int>());
  TEST_ASSERT_EQUAL_UINT32(45, bebe["age_s"].as<uint32_t>());
  TEST_ASSERT_TRUE(bebe["ok"].as<bool>());

  JsonObject sala = chans[2];  // sin datos: claves presentes con null
  TEST_ASSERT_TRUE(sala["t"].isNull());
  TEST_ASSERT_EQUAL_UINT32(8, sala.size());  // las 8 claves siempre presentes
  TEST_ASSERT_TRUE(sala["age_s"].isNull());
  TEST_ASSERT_FALSE(sala["ok"].as<bool>());

  JsonObject ext = chans[8];
  TEST_ASSERT_EQUAL_STRING("rtd_exterior", ext["id"]);
  TEST_ASSERT_EQUAL_FLOAT(24.10f, ext["t"].as<float>());
  TEST_ASSERT_TRUE(ext["h"].isNull());
  TEST_ASSERT_TRUE(ext["bat"].isNull());

  TEST_ASSERT_EQUAL_FLOAT(3.74f, d["delta_ext"]["hab_bebe"].as<float>());
  TEST_ASSERT_EQUAL_UINT32(1, d["delta_ext"].as<JsonObject>().size());

  JsonArray un = d["unassigned"];
  TEST_ASSERT_EQUAL_UINT32(1, un.size());
  TEST_ASSERT_EQUAL_STRING("A4:C1:38:12:34:56", un[0]["mac"]);
  TEST_ASSERT_EQUAL_UINT32(44, un[0]["age_s"].as<uint32_t>());
}

static void test_no_time_gives_null_ts() {
  Channels ch;
  ch.loadDefaults();
  SensorTable st;
  LatestView v;
  buildLatest(ch, st, nullptr, 1000, v);
  JsonDocument d = render(v, 0);
  TEST_ASSERT_TRUE(d["ts"].isNull());
  TEST_ASSERT_EQUAL_UINT32(0, d["unassigned"].as<JsonArray>().size());
  TEST_ASSERT_TRUE(d["delta_ext"].is<JsonObject>());
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_shape_and_values);
  RUN_TEST(test_no_time_gives_null_ts);
  return UNITY_END();
}
