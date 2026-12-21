# Clima Casa PCB v2: mapa de pines del ESP32 y cambios de firmware

## Tabla de pines (ESP32-WROOM-32E, v2)

| Función | GPIO | Notas |
|---|---|---|
| SPI SCK (bus VSPI compartido) | IO18 | Va a los dos MAX31865 |
| SPI MOSI | IO23 | |
| SPI MISO | IO19 | Antes estaba en GPIO12, un pin de strapping que podía cambiar el voltaje de la flash al arrancar |
| RTD1 CS | IO25 | Antes estaba en GPIO2 (strapping). Tiene pull-up de 10 kΩ |
| RTD2 CS | IO26 | Pull-up de 10 kΩ |
| RTD1 DRDY | IO34 | Solo entrada, sin pull-up interno. No hace falta: según la hoja de datos del MAX31865, DRDY es «Active-Low Push-Pull Data-Ready Output» (pin 18 en la numeración citada; en el SSOP-20 de U6/U7 el símbolo de KiCad lo pone en el pin 1). Por eso se quitaron R33 y R43 |
| RTD2 DRDY | IO35 | Solo entrada; DRDY push-pull, sin pull-up (igual que RTD1) |
| RS485 RO, entrada UART | IO16 | Usar UART2 |
| RS485 DI, salida UART | IO17 | UART2 |
| RS485 DE/RE | IO4 | Pin de arranque (solo elige la variante del modo descarga): R13 de 10 kΩ a GND, así el SP3485 recibe durante el reset. 1 = transmitir, 0 = recibir. Usar el modo RS485 de la UART o conmutarlo a mano |
| RS232 RX | IO27 | UART1 remapeada |
| RS232 TX | IO33 | UART1. Antes estaba en GPIO9/10, que en los módulos con flash QIO no se pueden usar |
| LED de estado | IO2 | Encendido en alto, con 1 kΩ en serie. Antes estaba en GPIO15. El LED con su resistencia mantiene GPIO2 en bajo, así el modo de descarga funciona |
| BOOT | IO0 | Botón SW2 con pull-up de 10 kΩ, y Q2 para el auto-reset |
| RESET | EN | Botón SW1, red RC de 10 kΩ y 1 µF, Q1 para el auto-reset y U10 (supervisor MCP120 de 2,93 V, drenaje abierto) |
| UART0 TX / RX | IO1 / IO3 | Van al CP2102N para la consola REPL. RX0 tiene pull-up de 10 kΩ |
| Libres | IO12, IO13, IO14, IO15, IO21, IO22, IO32, IO36, IO39 | IO21 e IO22 quedan libres para un I2C futuro. IO12 e IO15 son pines de strapping: usarlos solo como salidas que arranquen en bajo |

## Cambios de firmware para Claude Code (rama fase-4)

1. Pasar la configuración de pines (config.py o su equivalente) a la tabla de arriba. Conviene una bandera `HW_REV = 2` que elija entre el mapa v1 y el v2, para seguir usando la placa actual.
2. SPI: `SPI(2, baudrate=1_000_000, polarity=0, phase=1, sck=18, mosi=23, miso=19)`. El MAX31865 usa modo SPI 1 o 3.
3. Los CS van en 25 y 26 y empiezan en alto. Los DRDY (34 y 35) se pueden leer en vez de usar un retardo fijo tras pedir la conversión.
4. El LED pasa a GPIO2 con lógica de encendido en alto. Revisar los patrones de parpadeo.
5. RS232: `UART(1, 9600, tx=33, rx=27)`.
6. RS485: `UART(2, ..., tx=17, rx=16)`, con IO4 controlando DE/RE. Si el puerto de MicroPython no expone el modo RS485, poner IO4 en 1 antes de escribir, esperar a que termine el envío con `uart.flush()` y luego volver a 0.
7. El SP3485 funciona a 3,3 V. Ya no se necesitan las conversiones de nivel ni los diodos de la v1, así que no hay cambios de lógica por ese lado.
8. Los MAX31865 se configuran por canal, según los puentes de soldadura:
   - 2 o 4 hilos: bit 4 de configuración (3WIRE) en 0.
   - 3 hilos: bit 4 en 1.
   - Rref = 430 Ω. Tanto 2/3 hilos como el filtro de 50/60 Hz deben poder configurarse.
9. El firmware congelado 0.7.x no cambia: mismo ESP32 y misma flash. Si se monta un WROOM-32E-N16, la flash es de 16 MB. El build de MicroPython vale igual, pero se puede ampliar la partición VFS.
10. Pines de arranque esperados en la v2: `strap=0x13` en la línea `boot` y en `/api/status → reset.strap_hex` (firmware ≥ 0.7.9). En la v1 es `0x1b` (GPIO2 y GPIO5 en alto por los CS). Si en la v2 aparece otro valor, algún pin de arranque quedó a medio nivel.
