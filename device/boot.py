# boot.py — Se ejecuta antes de main.py. Intencionalmente mínimo: cualquier
# error aquí dejaría la tarjeta sin aplicación, y sin download mode el REPL es
# la única vía de acceso. La lógica de arranque está en main.py.
import gc

gc.collect()
# Recolectar cada 8 KB asignados (antes de importar la app): menos basura
# acumulada y menos fragmentación. El montón de Python (56 KB iniciales) solo
# crece si una asignación falla tras recolectar, y entonces toma +56 KB de
# ESP-IDF que no devuelve. app.py reaplica config.GC_THRESHOLD_BYTES.
try:
    gc.threshold(8192)
except Exception:
    pass
