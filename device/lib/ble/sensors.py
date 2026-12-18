# sensors.py — Último estado de cada sensor BTHome visto, por MAC (lógica pura).
#
# El tiempo se inyecta en ms (core.clock.ms() en la tarjeta, enteros en las
# pruebas). Duplicados: pvvx repite cada medición en varios anuncios con el
# mismo packet id; un duplicado solo refresca RSSI y hora de recepción, no
# cuenta como paquete nuevo. pvvx puede alternar paquetes (T/H/batería y
# voltaje): se actualiza solo lo que trae cada uno.
#
# Salto brusco (core/jump.py): una T que se aleja más de jump_c100 de la última
# aceptada no reemplaza el valor; el sensor queda "suspect" hasta confirmar.
# Sin valor aceptado reciente (arranque sin registro) no hay salto: "confirming".
from core.jump import c100_range
from core.jump import check as jump_check


class SensorState:
    def __init__(self, mac):
        self.mac = mac
        self.temp_c100 = None
        self.hum_p100 = None
        self.battery = None
        self.voltage_mv = None
        self.rssi = 0
        self.last_rx_ms = 0      # último anuncio (incluye duplicados)
        self.last_value_ms = 0   # último paquete nuevo con mediciones
        self.packets = 0         # paquetes distintos
        self.adverts = 0         # anuncios (con duplicados)
        self.last_pid = None
        self.seeded = False      # valor precargado del último registro (sin RSSI)
        self.suspect = False     # la última T fue un salto brusco (no se usó)
        self.confirming = False  # sin referencia: esperando lecturas coherentes
        self.jumps = 0           # temperaturas rechazadas por salto
        self.jump_cand = None
        self.jump_n = 0


class SensorTable:
    def __init__(self, capacity, jump_c100=0, jump_confirm=3, jump_coh_c100=50):
        self.capacity = capacity
        self.jump_c100 = jump_c100
        self.jump_confirm = jump_confirm
        self.jump_coh = jump_coh_c100
        self.channels = None     # core.channels.Channels: rango plausible por MAC
        self._items = {}  # mac (bytes) → SensorState

    def __len__(self):
        return len(self._items)

    def values(self):
        return self._items.values()

    def get(self, mac):
        return self._items.get(mac)

    def clear(self):
        self._items = {}

    def _slot(self, mac):
        s = self._items.get(mac)
        if s is not None:
            return s
        if len(self._items) >= self.capacity:
            # Llena: sale el sensor que lleva más tiempo sin transmitir.
            oldest = None
            for st in self._items.values():
                if oldest is None or st.last_rx_ms < oldest.last_rx_ms:
                    oldest = st
            del self._items[oldest.mac]
        s = SensorState(mac)
        self._items[mac] = s
        return s

    def seed(self, mac, temp_c100, hum_p100, at_ms):
        """Precarga un valor guardado (tras un reinicio). No pisa datos reales."""
        s = self._slot(mac)
        if s.packets:
            return False
        s.temp_c100 = temp_c100
        s.hum_p100 = hum_p100
        s.last_value_ms = s.last_rx_ms = at_ms
        s.rssi = None
        s.seeded = True
        return True

    def update(self, mac, rssi, reading, now_ms):
        """Aplica una lectura BTHome. True si fue un paquete nuevo."""
        s = self._slot(mac)
        s.rssi = rssi
        seeded = s.seeded
        s.seeded = False
        s.last_rx_ms = now_ms
        s.adverts += 1

        pid = reading.packet_id
        if pid is not None:
            if s.last_pid == pid:
                return False  # duplicado
            s.last_pid = pid
        s.packets += 1

        if reading.temp_c100 is not None:
            lo, hi = c100_range(self.channels.by_mac(mac) if self.channels else None)
            # un valor precargado del último registro (<30 min) es referencia válida
            ref_ms = now_ms if seeded else s.last_value_ms
            acc, s.jump_cand, n = jump_check(s.temp_c100, ref_ms, s.jump_cand, s.jump_n,
                                             reading.temp_c100, now_ms, self.jump_c100,
                                             self.jump_confirm, 300000, self.jump_coh, lo, hi)
            if acc:
                s.temp_c100 = reading.temp_c100
                s.jump_n = 0
                s.suspect = s.confirming = False
            elif s.temp_c100 is not None:
                s.jump_n = n
                s.jumps += 1
                s.suspect, s.confirming = True, False
            else:                         # nunca hubo valor aceptado: no es un salto
                s.jump_n = n
                s.suspect, s.confirming = False, True
        if reading.hum_p100 is not None:
            s.hum_p100 = reading.hum_p100
        if reading.battery is not None:
            s.battery = reading.battery
        if reading.voltage_mv is not None:
            s.voltage_mv = reading.voltage_mv
        if reading.has_measurement():
            s.last_value_ms = now_ms
        return True
