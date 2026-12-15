#include "web_server.h"

#include <Arduino.h>
#include <ESPAsyncWebServer.h>

#include "ble/ble_scanner.h"
#include "core/latest.h"
#include "net/time_sync.h"
#include "rtd/rtd_manager.h"
#include "system/log.h"
#include "web/api_latest.h"
#include "web/api_status.h"
#include "web/page_minimal.h"

namespace cc::web {

namespace {

AsyncWebServer g_server(80);
const Channels* g_channels = nullptr;

// Buffers estáticos: los handlers corren todos en la tarea async_tcp (uno a
// la vez), así se evita gastar ~1,7 KB de su pila en cada petición.
SensorTable g_table_copy;
LatestView g_view;
RtdSample g_rtd[cfg::kRtdChannels];

void handleLatest(AsyncWebServerRequest* req) {
  const uint32_t now_ms = millis();
  ble::copyTable(g_table_copy);
  rtd::samples(g_rtd);
  buildLatest(*g_channels, g_table_copy, g_rtd, now_ms, g_view);

  AsyncResponseStream* res = req->beginResponseStream("application/json");
  res->addHeader("Cache-Control", "no-store");
  res->addHeader("Access-Control-Allow-Origin", "*");
  writeLatestJson(g_view, timesync::now(), now_ms / 1000, *res);
  req->send(res);
}

void handleStatus(AsyncWebServerRequest* req) {
  AsyncResponseStream* res = req->beginResponseStream("application/json");
  res->addHeader("Cache-Control", "no-store");
  res->addHeader("Access-Control-Allow-Origin", "*");
  writeStatusJson(*g_channels, *res);
  req->send(res);
}

void handleRoot(AsyncWebServerRequest* req) {
  AsyncWebServerResponse* res =
      req->beginResponse(200, "text/html; charset=utf-8",
                         reinterpret_cast<const uint8_t*>(kPageMinimal), sizeof(kPageMinimal) - 1);
  res->addHeader("Cache-Control", "no-cache");
  req->send(res);
}

}  // namespace

void begin(const Channels* channels) {
  g_channels = channels;
  g_server.on("/api/latest", HTTP_GET, handleLatest);
  g_server.on("/api/status", HTTP_GET, handleStatus);
  g_server.on("/", HTTP_GET, handleRoot);
  g_server.onNotFound([](AsyncWebServerRequest* req) {
    req->send(404, "application/json", "{\"error\":\"not_found\"}");
  });
  g_server.begin();
  LOGI("web", "servidor HTTP en el puerto 80");
}

}  // namespace cc::web
