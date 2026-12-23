"""ESP32 simulado con el formato real de /api/latest, /api/channels e /api/history."""
import asyncio
import copy

import httpx

from app.collectors.backfill import HistorySync
from app.collectors.gateway import GatewayClient, GatewayState

NOW = 1798066650        # la última ventana cerrada es la de 1798066200
URL = "http://esp32"
CHANNELS = {
    "v": 1, "tz_offset_s": -18000, "baby": "hab_principal", "exterior": "rtd_exterior",
    "list": [{"kind": "ble", "id": "hab_principal", "rtd": None},
             {"kind": "ble", "id": "hab_bebe", "rtd": None},
             {"kind": "rtd", "id": "rtd_exterior", "rtd": 1}],
    "channels": {"hab_principal": {"name": "Cuna", "mac": "A4:C1:38:00:00:01"},
                 "hab_bebe": {"name": "Bebé", "mac": ""},
                 "rtd_exterior": {"name": "Exterior"}},
}
LATEST = {
    "v": 1, "ts": NOW, "uptime_s": 3160, "unassigned": [],
    "channels": [
        {"id": "hab_principal", "name": "Cuna", "t": 29.73, "h": 53.2, "bat": 100, "rssi": -80,
         "age_s": 19, "ok": True},
        {"id": "hab_bebe", "name": "Bebé", "t": None, "h": None, "bat": None, "rssi": None,
         "age_s": None, "ok": False},
        {"id": "rtd_exterior", "name": "Exterior", "t": 28.21, "h": None, "bat": None,
         "rssi": None, "age_s": 17, "ok": True}],
    "delta_ext": {"hab_principal": 1.52},
}
COLS = ["hab_principal.t", "hab_principal.h", "hab_bebe.t", "hab_bebe.h", "rtd_exterior.t"]


class FakeEsp32:
    def __init__(self, first=NOW - 2 * 86400, last=1798066200, first_day="20261222"):
        self.rows = [[ts, 29.5, 53.0, None, None, 28.0]
                     for ts in range(first // 300 * 300, last + 1, 300)]
        self.latest = copy.deepcopy(LATEST)
        self.first_day = first_day
        self.queue = []         # respuestas o excepciones que salen antes que las normales
        self.calls = []
        self.active = self.max_active = 0

    async def __call__(self, request):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0)
        self.active -= 1
        self.calls.append(request.url.path)
        if self.queue:
            item = self.queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        q = request.url.params
        if request.url.path == "/api/latest":
            return httpx.Response(200, json=self.latest)
        if request.url.path == "/api/channels":
            return httpx.Response(200, json=CHANNELS)
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"storage": {"first_day": self.first_day}})
        if request.url.path == "/api/history":
            rows = [r for r in self.rows if int(q["from"]) <= r[0] <= int(q["to"])]
            return httpx.Response(200, json={"v": 1, "step": 300, "cols": COLS, "rows": rows})
        return httpx.Response(404)


class Rig:
    """Cliente, estado e historial conectados al ESP32 simulado, con reloj manual."""

    def __init__(self, db, esp=None, now=NOW):
        self.esp, self.db, self.now, self.slept = esp or FakeEsp32(), db, now, []
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.esp))
        self.client = GatewayClient(self.http, URL, self._sleep)
        self.state = GatewayState(db, lambda: self.now)
        self.history = HistorySync(self.client, self.state, db, lambda: self.now, self._sleep)

    async def _sleep(self, seconds):
        self.slept.append(seconds)
