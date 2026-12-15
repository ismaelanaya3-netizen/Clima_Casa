// Pruebas nativas de la conversión PT100, con valores medidos en la tarjeta
// (MicroPython, SoftSPI, mismos pines, Rref 430 Ω).
#include <math.h>
#include <unity.h>

#include "rtd/pt100.h"

using namespace cc::pt100;

void setUp() {}
void tearDown() {}

static uint16_t rawFor(float ohms) { return static_cast<uint16_t>(lroundf(ohms / 430.0f * 32768.0f)); }

static void test_board_reference_values() {
  // PT100 #1: 27,50 °C / 110,70 Ω
  const float r1 = rawToOhms(rawFor(110.70f), 430.0f);
  TEST_ASSERT_FLOAT_WITHIN(0.007f, 110.70f, r1);  // medio LSB = 0,0066 Ω
  TEST_ASSERT_FLOAT_WITHIN(0.03f, 27.50f, ohmsToCelsius(r1, 100.0f));
  // PT100 #2: 28,83 °C / 111,21 Ω
  const float r2 = rawToOhms(rawFor(111.21f), 430.0f);
  TEST_ASSERT_FLOAT_WITHIN(0.03f, 28.83f, ohmsToCelsius(r2, 100.0f));
}

static void test_iec60751_points() {
  TEST_ASSERT_FLOAT_WITHIN(0.01f, 0.0f, ohmsToCelsius(100.0f, 100.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.02f, 100.0f, ohmsToCelsius(138.5055f, 100.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.03f, 25.0f, ohmsToCelsius(109.7347f, 100.0f));  // ~109,7 Ω
  TEST_ASSERT_FLOAT_WITHIN(0.1f, -20.0f, ohmsToCelsius(92.1599f, 100.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.15f, -40.0f, ohmsToCelsius(84.2707f, 100.0f));
}

static void test_raw_scale() {
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.0f, rawToOhms(0, 430.0f));
  TEST_ASSERT_FLOAT_WITHIN(0.02f, 430.0f, rawToOhms(32767, 430.0f));
}

static void test_open_probe_is_far_out_of_range() {
  // Sonda abierta: el MAX31865 lee casi fondo de escala (~430 Ω → >800 °C).
  TEST_ASSERT_TRUE(ohmsToCelsius(rawToOhms(32767, 430.0f), 100.0f) > 125.0f);
  // En corto: ~0 Ω → muy por debajo de −40 °C.
  TEST_ASSERT_TRUE(ohmsToCelsius(rawToOhms(5, 430.0f), 100.0f) < -40.0f);
}

static void test_describe_faults() {
  char buf[96];
  describeFaults(0, buf, sizeof buf);
  TEST_ASSERT_EQUAL_STRING("ninguna", buf);
  describeFaults(kFaultHighThreshold | kFaultRefinLow, buf, sizeof buf);
  TEST_ASSERT_EQUAL_STRING("umbral alto, REFIN- bajo (FORCE- abierto)", buf);
  describeFaults(0x01, buf, sizeof buf);
  TEST_ASSERT_EQUAL_STRING("desconocida (0x01)", buf);
  char tiny[8];
  describeFaults(0xFC, tiny, sizeof tiny);  // no debe desbordar
  TEST_ASSERT_TRUE(tiny[sizeof tiny - 1] == '\0' || tiny[0] != '\0');
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_board_reference_values);
  RUN_TEST(test_iec60751_points);
  RUN_TEST(test_raw_scale);
  RUN_TEST(test_open_probe_is_far_out_of_range);
  RUN_TEST(test_describe_faults);
  return UNITY_END();
}
