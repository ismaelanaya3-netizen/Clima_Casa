# main.py — Solo lo mínimo: Ctrl-C desactivado y system/start.py (arranque con
# modo seguro, ventana de 2 s, modo envío). start.py va congelado en el firmware
# propio (0.7.0) y en /lib con el genérico; main.py queda en el VFS.
try:
    import micropython

    micropython.kbd_intr(-1)
except KeyboardInterrupt:      # un 0x03 que llegó justo antes de desactivarlo
    import micropython

    micropython.kbd_intr(-1)

try:
    from system import start
except BaseException as e:  # noqa: BLE001 — sin start no hay app: REPL para repararlo
    print("[main] no se pudo importar system/start: %r; quedo en el REPL "
          "(tools/deploy.py vuelve a copiar /lib)" % e)
    micropython.kbd_intr(3)
else:
    start.run()
