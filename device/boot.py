# boot.py — Se ejecuta antes de main.py. Intencionalmente mínimo: cualquier
# error aquí dejaría la tarjeta sin aplicación, y sin download mode el REPL es
# la única vía de acceso. La lógica de arranque está en main.py.
import gc

gc.collect()
