"""devtests.py — Pruebas en la tarjeta que lanza tools/deploy.py.

  memprofile  RAM que ocupa cada módulo al importarse (en modo seguro).
  tlstest     prueba de TLS EN VIVO (device/lib/sync/tlstest.py): 20 conexiones
              HTTPS con WiFi, BLE y web activos, sin reiniciar. Con --load
              http://<ip> el PC hace de dashboard exigente mientras dura la
              prueba (/api/latest cada 2 s y el historial de 7 días completo
              cada 20 s), para medir el peor caso real; abrir además el
              dashboard en el navegador también vale.
"""
import http.client
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# Se ejecuta EN la tarjeta (modo seguro, sin WDT ni radios): importa los
# módulos de la app uno a uno y mide la memoria viva del montón de Python.
MEMPROFILE = r"""
import gc
try:
    import esp32
except ImportError:
    esp32 = None
def big():
    if esp32 is None:
        return 0
    return max(b for _t, _f, b, _m in esp32.idf_heap_info(esp32.HEAP_DATA))
# Primero los módulos del sistema (congelados o en C): así su costo no se
# atribuye al primer módulo de la app que los importa.
BASE = ("micropython", "struct", "json", "machine", "asyncio", "network", "bluetooth",
        "ntptime", "socket", "ssl")
# Residentes: los que quedan cargados con la app corriendo (0.6.1).
MODS = BASE + ("config", "core.clock", "core.timeutil", "system.log", "system.rtcstate",
        "system.bootstate", "system.health", "system.console", "core.lazy", "core.channels",
        "core.jump", "core.latest", "ble.bthome", "ble.sensors", "storage.record",
        "storage.store", "core.aggregate", "system.led", "system.wifi", "system.ntp",
        "sync.trigger", "rtd.pt100", "rtd.max31865", "rtd.manager", "web.jsonstream",
        "ble.scanner", "web.query", "web.server", "web.watchdog", "web.api", "app")
# Bajo demanda: se cargan al usarlos y se descargan (core.lazy) — no cuentan en reposo.
LAZY = ("system.events", "system.bootinfo", "system.bootview", "core.settings", "core.history", "rtd.setup",
        "web.api_status", "appboot", "ble.capture", "sync.tlsctx", "sync.tlstest", "sync.runner",
        "system.degraded", "sync.quiet", "sync.memwatch", "sync.post", "sync.conn", "sync.payload", "sync.httpresp",
        "sync.live", "sync.tg", "alerts.summary", "alerts.outbox", "alerts.render", "alerts.engine")
gc.collect()
base = gc.mem_alloc()
print("MEMPROFILE inicio: vivo %d B, bloque idf %d B" % (base, big()))
res = None
for m in MODS + ("--",) + LAZY:
    if m == "--":
        res = b
        print("MEMPROFILE residente: %d B vivos (lo que queda cargado con la app)" % b)
        print("  -- bajo demanda (se descargan tras usarlos):")
        continue
    gc.collect()
    a = gc.mem_alloc()
    try:
        __import__(m)
        err = ""
    except Exception as e:
        err = " ERROR %r" % e
    gc.collect()
    b = gc.mem_alloc()
    print("  %-16s +%6d B   vivo %6d B   bloque idf %6d%s" % (m, b - a, b, big(), err))
print("MEMPROFILE total: %d B vivos tras importar todo; bajo demanda %d B (montón inicial: 57344 B)"
      % (b, b - res))
"""


def memprofile(port, enter_safe, leave_safe, mpremote):
    enter_safe(port)
    print("→ midiendo importaciones en la tarjeta…")
    mpremote(port, "exec", MEMPROFILE, check=False)
    leave_safe(port)



# ---------------------------------------------------------------- tlstest

TOKEN_TLS = b"#clima:tlst:9d4e#"


class Load(threading.Thread):
    """Simula un dashboard exigente contra la tarjeta (hilo aparte)."""

    def __init__(self, base, latest_s=2.0, history_s=20.0):
        threading.Thread.__init__(self, daemon=True)
        self.base = base.rstrip("/")
        self.latest_s = latest_s
        self.history_s = history_s
        self.stop = False
        self.n = {"latest": 0, "history": 0, "busy": 0, "cut": 0, "error": 0, "bytes": 0}
        self.worst_ms = 0

    def _get(self, path, kind):
        t = time.time()
        try:
            with urllib.request.urlopen(self.base + path, timeout=20) as r:
                self.n["bytes"] += len(r.read())
            self.n[kind] += 1
        except urllib.error.HTTPError as e:
            self.n["busy" if e.code == 503 else "error"] += 1
        except (ConnectionError, http.client.RemoteDisconnected):
            self.n["cut"] += 1           # la tarjeta cerró sin responder
        except urllib.error.URLError as e:
            self.n["cut" if isinstance(e.reason, ConnectionError) else "error"] += 1
        except Exception:  # noqa: BLE001 — timeout, conexión rechazada…
            self.n["error"] += 1
        self.worst_ms = max(self.worst_ms, int((time.time() - t) * 1000))

    def run(self):
        ids = ""
        try:
            with urllib.request.urlopen(self.base + "/api/channels", timeout=10) as r:
                ids = ",".join(c["id"] for c in json.load(r).get("list", []))
        except Exception as e:  # noqa: BLE001
            print("  ⚠ carga: /api/channels falló (%s); solo /api/latest" % e)
        last_h = 0
        while not self.stop:
            self._get("/api/latest", "latest")
            if ids and time.time() - last_h >= self.history_s:
                last_h = time.time()
                now = int(time.time())
                q = urllib.parse.urlencode({"ch": ids, "from": now - 7 * 86400, "to": now,
                                            "step": 1800})
                self._get("/api/history?" + q, "history")
            time.sleep(self.latest_s)

    def summary(self):
        n = self.n
        return ("carga del PC: %d latest + %d historial OK, %d ocupado (503), %d cortadas"
                " sin respuesta, %d otro error, %.0f KB, respuesta más lenta %d ms" % (
                    n["latest"], n["history"], n["busy"], n["cut"], n["error"],
                    n["bytes"] / 1024, self.worst_ms))


PATHS = {"apps": b"a", "tg": b"t", "all": b"b", "head": b"h", "ca": b"c"}


def ca_line(i):
    """Una línea del diagnóstico de la carga de la CA (0.7.8; = sync/live.py)."""
    return ("paso ca: fallo al cargar %s, certificado %s de %s (%s B): %s | archivo %s B, stat %s B,"
            " BEGIN %s, PEM %s | %s s desde el arranque, contexto n.º %s%s, %s handshakes"
            " antes | ESP-IDF %s B, bloque %s B, gc libre %s B" % (
                i["file"], i["cert"], i["certs"], i["cert_len"], i["err"], i["size"],
                i["stat"], i["begin"], "completo" if i["pem_ok"] else "INCOMPLETO",
                i["up_s"], i["ctx_n"], " (el primero)" if i["first"] else "", i["hs_n"],
                i["idf"], i["big"], i["gc_free"]))


def order(path=None, gate=False, summary=False):
    """La orden tlstest con sus opciones (0.7.6): TOKEN_TLS + letras + "\r".
    summary (0.8.0): s = resumen [PRUEBA] de las últimas 15 h a Telegram."""
    return (TOKEN_TLS + (PATHS[path] if path else b"") + (b"g" if gate else b"")
            + (b"s" if summary else b"") + b"\r")


def tlstest(port, open_serial, load_url=None, timeout_s=900, path=None, gate=False,
            summary=False):
    load = None
    if load_url:
        load = Load(load_url)
        load.start()
        print("→ carga tipo dashboard contra %s (latest cada 2 s, historial 7 d cada 20 s)"
              % load_url)
        time.sleep(3)
    s = open_serial(port)
    print("→ orden tlstest por el serial (la app sigue corriendo; Ctrl-C aborta el monitor)")
    buf = b""
    started = False
    tg_ok = None
    last = 0
    t0 = time.time()
    result = None
    try:
        while time.time() - t0 < timeout_s and result is None:
            if not started and time.time() - last >= 0.5:
                s.write(b"\r" + order(path, gate, summary))
                last = time.time()
                if time.time() - t0 > 20:
                    raise SystemExit("La tarjeta no respondió a la orden tlstest: ¿firmware"
                                     " anterior a 0.6.0, o está en modo seguro?")
            buf += s.read(512)
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                text = line.decode("utf-8", "replace").rstrip()
                if "tlstest" in text:
                    started = True
                if text.startswith("[tlstest] FIN "):
                    result = json.loads(text[len("[tlstest] FIN "):])
                elif text:
                    print("  " + text)
        if summary and result is not None and result.get("summary") and not result.get("abort"):
            tg_ok = _follow_tgtest(s)
    except KeyboardInterrupt:
        print("\n(monitor interrumpido; la prueba sigue en la tarjeta: /api/status → tlstest)")
    finally:
        s.close()
        if load:
            load.stop = True
    if load:
        print("  " + load.summary())
    if result is None:
        print("✗ sin resultado final por el serial. Revisa /api/status → tlstest y"
              " /tlstest.json (si la tarjeta se reinició: deploy.py lasterror).")
        return False
    r = result
    if r.get("abort"):                   # 0.7.7: validación previa o error repetido
        print("\n✗ tlstest abortado: %s" % r["abort"])
        if not r.get("done"):
            return False
    if r.get("note"):
        print("  aviso: %s" % r["note"])
    print("\n=== tlstest %s%s: %d/%d OK, errores %s" % (
        r.get("mode") or "?", " (con gate)" if r.get("gate") else "", r["ok"], r["n"],
        r["errors"] or "ninguno"))
    if "fail_at" in r:                   # 0.7.6
        print("    reintentos por memoria: %d (salvaron %d envíos); fallos por paso@host: %s"
              % (r["retries"], r["retried"], r["fail_at"] or "ninguno"))
        f = r.get("last_fail")
        if f:
            print("    último fallo: %s en %s de %s; ESP-IDF %s B, bloque %s B (antes del"
                  " handshake %s B); web abiertos %s, en TIME_WAIT ~%s" % (
                      f["err"], f["step"], f["host"], f["idf"], f["big"], f["big_pre"],
                      f["web_open"], f["web_tw"]))
        ca = r.get("ca_fails")
        if ca:                           # 0.7.8: fallos al cargar la CA (salieran o no)
            print("    carga de CA con fallo: %d (primer intento: %s)" % (ca, r.get("ca_first")))
            print("    " + ca_line(r["ca_fail"]))
        if r.get("gate"):
            print("    con gate: %d en vivo, %d al modo por reinicio (%s%% en vivo)"
                  % (r["ok"], r["gated"], r.get("live_pct")))
        print("    bloque mayor de ESP-IDF antes del handshake, mín: %s B (gate: %s B)"
              % (r.get("idf_pre_hs_big_min"), r.get("gate_big") or 0))
    print("    ESP-IDF libre: antes %d B, mínimo en handshake %d B (bloque mayor mín %d B)"
          % (r["idf_free_before"], r["idf_free_min"], r["idf_largest_min"]))
    if "gc_headroom_min" in r:          # 0.7.3: margen VIVO (sin basura)
        print("    montón Python: capacidad %s B, vivo máx %s B → margen vivo mín %s B"
              " (asignado máx con basura %s B; métrica vieja gc_free_min %s B)"
              % (r.get("gc_cap"), r.get("gc_live_max"), r["gc_headroom_min"],
                 r.get("gc_alloc_max"), r.get("gc_free_min")))
        if "idf_pre_hs_min" in r:        # 0.7.4: mismo camino que el envío en vivo
            print("    camino del envío en vivo (%s): %s handshakes, %s B enviados; ESP-IDF"
                  " antes del handshake mín %s B; crecimientos del montón %s (memwatch)"
                  % (r.get("mode"), r.get("hs"), r.get("bytes"), r["idf_pre_hs_min"],
                     r.get("gc_grew")))
        pg, pi = r.get("phase_gc_max") or [0, 0, 0], r.get("phase_idf_max") or [0, 0, 0]
        print("    por fase (máx) contexto+CA / handshake / respuesta: Python vivo"
              " %d / %d / %d B, ESP-IDF %d / %d / %d B" % tuple(pg + pi))
    else:
        print("    montón Python libre mín %s B" % r.get("gc_free_min"))
    print("    handshake prom %s ms, máx %d ms; web servidas %d, en 503 %s, cerradas sin"
          " respuesta durante el envío: %s por el límite de sockets + %s por plazo"
          % (r.get("ms_avg"), r["ms_max"], r["http_served"], r.get("http_held"),
             r.get("http_dropped", "?"), r.get("http_lost", "?")))
    print("    criterio (%s): %s" % (r["criterion"], "PASA ✓" if r["pass"] else "NO PASA ✗"))
    if "idf_ok" in r:
        print("    ESP-IDF (aparte, para calibrar el gate): %s" % ("ok" if r["idf_ok"] else
                                                                  "por debajo"))
    if not r["http_served"]:
        print("    ⚠ ninguna petición web durante la prueba: repítela con --load o con el"
              " dashboard abierto para medir el peor caso.")
    if summary:
        print("    resumen de prueba por el modo envío (tgtest): %s" % {
            True: "ENVIADO ✓", False: "NO SALIÓ ✗", None: "sin dato (ver /api/status →"
            " sync.last)"}[tg_ok])
        return r["pass"] and bool(tg_ok)
    return r["pass"]


def _follow_tgtest(s, timeout_s=120):
    """0.8.1: tras el FIN, la tarjeta se reinicia en modo envío (sr=tgtest) y manda
    el resumen de prueba. Sigue el serial hasta «[sync] fin». → True/False/None."""
    print("→ resumen de prueba: la tarjeta se reinicia en modo envío por reinicio…")
    buf, ok, t0 = b"", None, time.time()
    while time.time() - t0 < timeout_s:
        buf += s.read(512)
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            text = line.decode("utf-8", "replace").rstrip()
            if not text.startswith("[sync]"):
                continue
            print("  " + text)
            if text.startswith("[sync] Telegram "):
                ok = text.startswith("[sync] Telegram OK")
            if text.startswith("[sync] fin"):
                return ok
    return ok


if __name__ == "__main__":
    sys.exit("Usar desde tools/deploy.py (tlstest / memprofile).")
