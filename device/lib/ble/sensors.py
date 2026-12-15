# sensors.py — Último estado de cada sensor BTHome visto, por MAC (lógica pura).
#
# El tiempo se inyecta en ms (core.clock.ms() en la tarjeta, enteros en las
# pruebas). Duplicados: pvvx repite cada medición en varios anuncios con el
# mismo packet id; un duplicado solo refresca RSSI y hora de recepción, no
# cuenta como paquete nuevo. pvvx puede alternar paquetes (T/H/batería y
# voltaje): se actualiza solo lo que trae cada uno.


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


class SensorTable:
    def __init__(self, capacity):
        self.capacity = capacity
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

    def update(self, mac, rssi, reading, now_ms):
        """Aplica una lectura BTHome. True si fue un paquete nuevo."""
        s = self._slot(mac)
        s.rssi = rssi
        s.last_rx_ms = now_ms
        s.adverts += 1

        pid = reading.packet_id
        if pid is not None:
            if s.last_pid == pid:
                return False  # duplicado
            s.last_pid = pid
        s.packets += 1

        if reading.temp_c100 is not None:
            s.temp_c100 = reading.temp_c100
        if reading.hum_p100 is not None:
            s.hum_p100 = reading.hum_p100
        if reading.battery is not None:
            s.battery = reading.battery
        if reading.voltage_mv is not None:
            s.voltage_mv = reading.voltage_mv
        if reading.has_measurement():
            s.last_value_ms = now_ms
        return True
