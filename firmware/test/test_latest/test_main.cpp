// Pruebas nativas de canales y de la vista "latest".
#include <unity.h>

#include "core/latest.h"

using namespace cc;

static Channels channels;
static SensorTable sensors;
static LatestView view;

void setUp() {
  channels.loadDefaults();
  sensors.clear();
}
void tearDown() {}

static MacAddr mac(const char* s) {
  MacAddr m;
  MacAddr::parse(s, m);
  return m;
}

static bthome::Reading th(uint8_t pid, int16_t t, uint16_t h, uint8_t bat) {
  bthome::Reading r;
  r.has_packet_id = true; r.packet_id = pid;
  r.has_temp = true; r.temp_c100 = t;
  r.has_hum = true; r.hum_p100 = h;
  r.has_battery = true; r.battery_pct = bat;
  return r;
}

static void test_defaults() {
  TEST_ASSERT_EQUAL_UINT32(cfg::kChannels, channels.size());
  TEST_ASSERT_EQUAL_INT(0, channels.indexOf("hab_bebe"));
  TEST_ASSERT_EQUAL_INT(8, channels.indexOf("rtd_exterior"));
  TEST_ASSERT_EQUAL_INT(-1, channels.indexOf("nada"));
  TEST_ASSERT_EQUAL(ChannelKind::Rtd, channels.at(8).kind);
  TEST_ASSERT_EQUAL_UINT8(1, channels.at(8).rtd_index);
}

static void test_no_data_means_not_ok_and_unassigned_listed() {
  sensors.update(mac("A4:C1:38:00:00:01"), -60, th(1, 2700, 6000, 90), 5000);
  buildLatest(channels, sensors, nullptr, 10000, view);
  TEST_ASSERT_EQUAL_UINT32(cfg::kChannels, view.n_ch);
  TEST_ASSERT_FALSE(view.ch[0].ok);
  TEST_ASSERT_FALSE(view.ch[0].has_t);
  TEST_ASSERT_EQUAL_UINT32(1, view.n_un);
  TEST_ASSERT_EQUAL_INT16(2700, view.un[0].t_c100);
  TEST_ASSERT_EQUAL_UINT32(5, view.un[0].age_s);
  TEST_ASSERT_EQUAL_INT(8, view.ext_index);
}

static void test_assigned_sensor_with_offsets_and_staleness() {
  Channel& bebe = channels.at(0);
  bebe.mac = mac("A4:C1:38:00:00:01");
  bebe.t_offset_c100 = -30;
  bebe.h_offset_p100 = 9950;  // fuerza el recorte a 100 %
  sensors.update(bebe.mac, -60, th(1, 2784, 6120, 92), 1000);

  buildLatest(channels, sensors, nullptr, 46000, view);
  TEST_ASSERT_TRUE(view.ch[0].ok);
  TEST_ASSERT_EQUAL_INT16(2754, view.ch[0].t_c100);
  TEST_ASSERT_EQUAL_UINT16(10000, view.ch[0].h_p100);
  TEST_ASSERT_EQUAL_UINT8(92, view.ch[0].bat);
  TEST_ASSERT_EQUAL_UINT32(45, view.ch[0].age_s);
  TEST_ASSERT_EQUAL_UINT32(0, view.n_un);  // ya no aparece como sin asignar

  buildLatest(channels, sensors, nullptr, 1000 + (cfg::kSensorStaleS + 1) * 1000, view);
  TEST_ASSERT_FALSE(view.ch[0].ok);  // vencido
  TEST_ASSERT_TRUE(view.ch[0].has_t);
}

static void test_rtd_and_delta_ext() {
  channels.at(0).mac = mac("A4:C1:38:00:00:01");
  sensors.update(channels.at(0).mac, -60, th(1, 2784, 6120, 92), 1000);
  RtdSample rtd[cfg::kRtdChannels];
  rtd[1].valid = true; rtd[1].temp_c100 = 2410; rtd[1].last_ms = 2000;

  buildLatest(channels, sensors, rtd, 3000, view);
  TEST_ASSERT_TRUE(view.ch[8].ok);
  TEST_ASSERT_FALSE(view.ch[8].has_h);
  TEST_ASSERT_FALSE(view.ch[7].ok);  // RTD #1 sin lectura válida
  int16_t d = 0;
  TEST_ASSERT_TRUE(deltaExt(view, 0, d));
  TEST_ASSERT_EQUAL_INT16(374, d);
  TEST_ASSERT_FALSE(deltaExt(view, 8, d));  // el propio exterior
  TEST_ASSERT_FALSE(deltaExt(view, 1, d));  // canal sin datos
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_defaults);
  RUN_TEST(test_no_data_means_not_ok_and_unassigned_listed);
  RUN_TEST(test_assigned_sensor_with_offsets_and_staleness);
  RUN_TEST(test_rtd_and_delta_ext);
  return UNITY_END();
}
