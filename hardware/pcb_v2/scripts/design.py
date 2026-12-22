# design.py - Definicion de la PCB v2 de Clima Casa (fuente unica de verdad).
# Cada parte: ref, (lib, simbolo), valor, footprint, {pin: red}, lcsc, nota
# Pines no listados quedan como no-conexion (NC) en el esquematico.

FP_R = "Resistor_SMD:R_0805_2012Metric"
FP_C = "Capacitor_SMD:C_0805_2012Metric"
FP_C1206 = "Capacitor_SMD:C_1206_3216Metric"
FP_LED = "LED_SMD:LED_0805_2012Metric"
FP_SJ2 = "Jumper:SolderJumper-2_P1.3mm_Open_RoundedPad1.0x1.5mm"
FP_SJ3 = "Jumper:SolderJumper-3_P1.3mm_Open_RoundedPad1.0x1.5mm_NumberLabels"
FP_TP = "TestPoint:TestPoint_Pad_D1.5mm"
FP_SMA = "Diode_SMD:D_SMA"
FP_SMB = "Diode_SMD:D_SMB"
FP_TB2 = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_PT-1,5-2-3.5-H_1x02_P3.50mm_Horizontal"
FP_TB3 = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_PT-1,5-3-3.5-H_1x03_P3.50mm_Horizontal"
FP_TB4 = "TerminalBlock_Phoenix:TerminalBlock_Phoenix_PT-1,5-4-3.5-H_1x04_P3.50mm_Horizontal"
FP_SW = "Button_Switch_SMD:SW_SPST_TL3342"
FP_MH = "MountingHole:MountingHole_3.2mm_M3"

R = ("Device", "R")
C = ("Device", "C")
CP = ("Device", "C_Polarized")

PV = "por verificar"
parts = []


def add(ref, sym, value, fp, pins, lcsc=PV, note=""):
    parts.append(dict(ref=ref, lib=sym[0], sym=sym[1], value=value, fp=fp,
                      pins=pins, lcsc=lcsc, note=note))


def r(ref, val, a, b, lcsc=PV, note=""):
    add(ref, R, val, FP_R, {"1": a, "2": b}, lcsc, note)


def c(ref, val, a, b, fp=FP_C, lcsc=PV, note=""):
    add(ref, C, val, fp, {"1": a, "2": b}, lcsc, note)


GND = "GND"
V3 = "+3V3"
V5 = "+5V"

# ---------------- ESP32 ----------------
add("U1", ("RF_Module", "ESP32-WROOM-32D"), "ESP32-WROOM-32E-N16",
    "RF_Module:ESP32-WROOM-32D",
    {"1": GND, "15": GND, "38": GND, "39": GND, "2": V3, "3": "EN",
     "6": "DRDY1", "7": "DRDY2", "9": "RS232_TX", "10": "RTD1_CS",
     "11": "RTD2_CS", "12": "RS232_RX", "24": "LED_STAT", "25": "IO0",
     "26": "RS485_DE", "27": "RS485_RO", "28": "RS485_DI", "30": "SPI_SCK",
     "31": "SPI_MISO", "34": "U0RXD", "35": "U0TXD", "37": "SPI_MOSI"},
    PV, "Modulo al borde, antena fuera del tablero o sobre zona sin cobre")
c("C1", "100n", V3, GND, lcsc="C49678", note="Junto al pin 2 del modulo")
c("C2", "22u/10V", V3, GND, fp=FP_C1206, note="Junto al modulo")
add("C3", CP, "100u/10V polimero", "Capacitor_SMD:CP_Elec_6.3x5.4", {"1": V3, "2": GND}, PV,
    "Bulk para picos de RF, junto al modulo; polimero de bajo ESR (2026-12-21: 220u -> 100u, "
    "menos corriente de arranque del USB; caida por WiFi ~0,08 V, lejos de los 2,93 V de U10)")
r("R1", "10k", V3, "EN", "C17414")
c("C4", "1u", "EN", GND, note="RC de EN")
r("R2", "10k", V3, "IO0", "C17414")
r("R3", "10k", V3, "U0RXD", "C17414", "Pull-up RX0")
add("U10", ("Power_Supervisor", "MCP120-xxxxTT"), "MCP120T-300I/TT",
    "Package_TO_SOT_SMD:SOT-23", {"1": "EN", "2": V3, "3": GND}, PV,
    "Supervisor de reset en EN: 2,93 V, drenaje abierto, activo en bajo, en paralelo con "
    "Q1/SW1 (R1 y C4 se mantienen). Confirmar umbral y retardo (>= 100 ms) en la hoja de datos")
add("SW1", ("Switch", "SW_Push"), "RESET", FP_SW, {"1": "EN", "2": GND})
add("SW2", ("Switch", "SW_Push"), "BOOT", FP_SW, {"1": "IO0", "2": GND})
r("R4", "1k", "LED_STAT", "LED_STAT_A", "C17513")
add("D1", ("Device", "LED"), "LED_STAT", FP_LED, {"2": "LED_STAT_A", "1": GND}, PV,
    "En GPIO2: ademas mantiene GPIO2 bajo para el modo descarga")

# ---------------- USB-C + CP2102N + auto-reset ----------------
add("J1", ("Connector", "USB_C_Receptacle_USB2.0_14P"), "USB-C",
    "Connector_USB:USB_C_Receptacle_HRO_TYPE-C-31-M-12",
    {"A1": GND, "A12": GND, "B1": GND, "B12": GND, "A4": "VBUS", "A9": "VBUS",
     "B4": "VBUS", "B9": "VBUS", "A5": "CC1", "B5": "CC2", "A6": "USB_DP",
     "B6": "USB_DP", "A7": "USB_DN", "B7": "USB_DN", "S1": GND}, "C165948")
r("R5", "5.1k", "CC1", GND, "C27834")
r("R6", "5.1k", "CC2", GND, "C27834")
add("U2", ("Power_Protection", "USBLC6-2SC6"), "USBLC6-2SC6",
    "Package_TO_SOT_SMD:SOT-23-6",
    {"1": "USB_DP", "6": "USB_DP", "3": "USB_DN", "4": "USB_DN", "5": "VBUS", "2": GND},
    "C7519")
add("U3", ("Interface_USB", "CP2102N-Axx-xQFN24"), "CP2102N-A02-GQFN24",
    "Package_DFN_QFN:QFN-24-1EP_4x4mm_P0.5mm_EP2.6x2.6mm",
    {"2": GND, "25": GND, "3": "USB_DP", "4": "USB_DN", "5": V3, "6": V3, "7": V3,
     "8": "VBUS_SNS", "9": "CP_RST", "20": "U0TXD", "21": "U0RXD", "19": "RTS",
     "23": "DTR"}, PV, "Autoalimentado desde +3V3 (VREGIN=VDD=VIO)")
r("R7", "22.1k", "VBUS", "VBUS_SNS")
r("R8", "47.5k", "VBUS_SNS", GND)
r("R9", "1k", V3, "CP_RST", "C17513")
c("C5", "100n", V3, GND, lcsc="C49678")
c("C6", "1u", V3, GND)
add("Q1", ("Transistor_BJT", "MMBT3904"), "MMBT3904", "Package_TO_SOT_SMD:SOT-23",
    {"1": "Q1_B", "2": "RTS", "3": "EN"}, "C20526")
add("Q2", ("Transistor_BJT", "MMBT3904"), "MMBT3904", "Package_TO_SOT_SMD:SOT-23",
    {"1": "Q2_B", "2": "DTR", "3": "IO0"}, "C20526")
r("R10", "10k", "DTR", "Q1_B", "C17414")
r("R11", "10k", "RTS", "Q2_B", "C17414")

# ---------------- Alimentacion ----------------
add("J2", ("Connector", "Screw_Terminal_01x02"), "VIN 5-24V", FP_TB2,
    {"1": "VIN_RAW", "2": GND})
add("F1", ("Device", "Polyfuse"), "1.5A hold 30V", "Fuse:Fuse_1206_3216Metric",
    {"1": "VIN_RAW", "2": "VIN_F"})
add("D2", ("Device", "D_Schottky"), "SS34", FP_SMA, {"2": "VIN_F", "1": "VIN"}, "C8678",
    "Proteccion contra polaridad invertida")
add("D3", ("Device", "D_TVS"), "SMBJ24CA", FP_SMB, {"1": "VIN", "2": GND})
add("C7", CP, "47u/35V", "Capacitor_SMD:CP_Elec_6.3x7.7", {"1": "VIN", "2": GND})
c("C8", "10u/50V", "VIN", GND, fp=FP_C1206)
c("C9", "100n/50V", "VIN", GND, lcsc="C49678")
add("U4", ("Regulator_Switching", "AP63205WU"), "AP63205WU-7",
    "Package_TO_SOT_SMD:TSOT-23-6",
    {"3": "VIN", "2": "VIN", "4": GND, "5": "SW", "6": "BST", "1": "5V_BUCK"}, PV,
    "Buck 3.8-32 V -> 5 V / 2 A")
c("C10", "100n", "BST", "SW", lcsc="C49678")
add("L1", ("Device", "L"), "4.7uH 3A", "Inductor_SMD:L_Bourns_SRN6045TA",
    {"1": "SW", "2": "5V_BUCK"}, PV, "Revisar valor en hoja de datos AP63205")
c("C11", "22u/10V", "5V_BUCK", GND, fp=FP_C1206)
c("C12", "22u/10V", "5V_BUCK", GND, fp=FP_C1206)
add("D4", ("Device", "D_Schottky"), "SS34", FP_SMA, {"2": "5V_BUCK", "1": V5}, "C8678",
    "OR-ing buck")
add("D5", ("Device", "D_Schottky"), "SS34", FP_SMA, {"2": "VBUS", "1": V5}, "C8678",
    "OR-ing USB")
add("C13", CP, "22u/16V", "Capacitor_SMD:CP_Elec_6.3x5.4", {"1": V5, "2": GND}, PV,
    "2026-12-21: 100u -> 22u (menos corriente de arranque del USB)")
c("C14", "10u", V5, GND)
add("U5", ("Regulator_Linear", "AP7361C-33E"), "AP7361C-33E-13",
    "Package_TO_SOT_SMD:SOT-223-3_TabPin2", {"1": V5, "2": GND, "3": V3}, PV,
    "LDO 1 A, caida 0,36 V")
c("C15", "22u/10V", V3, GND, fp=FP_C1206)
r("R12", "2k", V3, "LED_PWR_A")
add("D6", ("Device", "LED"), "LED_PWR", FP_LED, {"2": "LED_PWR_A", "1": GND})

# ---------------- RTD x2 (MAX31865, topologia del diseno original) ----------------
for n, (u, cs, drdy) in enumerate([("U6", "RTD1_CS", "DRDY1"), ("U7", "RTD2_CS", "DRDY2")], 1):
    p = "RTD%d_" % n
    b = 20 + n * 10  # base de numeracion de referencias
    add(u, ("Sensor_Temperature", "MAX31865xAP"), "MAX31865AAP+",
        "Package_SO:SSOP-20_5.3x7.2mm_P0.65mm",
        {"1": drdy, "2": V3, "3": p + "VDD", "4": p + "BIAS", "5": p + "BIAS",
         "6": p + "REFM", "7": p + "REFM", "8": p + "FP", "9": p + "F2",
         "10": p + "INP", "11": p + "INN", "12": p + "FN", "13": GND, "18": GND,
         "19": GND, "14": "SPI_MOSI", "15": "SPI_SCK", "16": cs, "17": "SPI_MISO"})
    add("FB%d" % n, ("Device", "FerriteBead_Small"), "600R@100MHz",
        "Inductor_SMD:L_0805_2012Metric", {"1": V3, "2": p + "VDD"})
    c("C%d" % (b + 1), "100n", p + "VDD", GND, lcsc="C49678")
    c("C%d" % (b + 2), "100n", V3, GND, lcsc="C49678", note="DVDD")
    c("C%d" % (b + 3), "100n", p + "INP", p + "INN", lcsc="C49678")
    r("R%d" % (b + 1), "430R 0.1%", p + "BIAS", p + "REFM", note="Rref PT100 (4300R para PT1000)")
    r("R%d" % (b + 2), "10k", V3, cs, "C17414", "Pull-up CS")
    add("JP%d" % (b + 1), ("Jumper", "SolderJumper_3_Open"), "FORCE2 GND|F+", FP_SJ3,
        {"1": GND, "2": p + "F2", "3": p + "FP"}, PV, "Seleccion 2/4 vs 3 hilos (como el original)")
    add("JP%d" % (b + 2), ("Jumper", "SolderJumper_2_Open"), "2/3 hilos", FP_SJ2,
        {"1": p + "INP", "2": p + "FP"})
    add("JP%d" % (b + 3), ("Jumper", "SolderJumper_2_Open"), "2 hilos", FP_SJ2,
        {"1": p + "FN", "2": p + "INN"})
    add("J%d" % (2 + n), ("Connector", "Screw_Terminal_01x04"), "PT100 %d" % n, FP_TB4,
        {"1": p + "FP", "2": p + "INP", "3": p + "INN", "4": p + "FN"})

# ---------------- RS485 (3,3 V) ----------------
add("U8", ("Interface_UART", "SP3485EN"), "SP3485EN-L/TR",
    "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm",
    {"1": "RS485_RO", "2": "RS485_DE", "3": "RS485_DE", "4": "RS485_DI", "5": GND,
     "6": "RS485_A", "7": "RS485_B", "8": V3}, "C8963")
c("C50", "100n", V3, GND, lcsc="C49678")
r("R13", "10k", "RS485_DE", GND, "C17414",
  "Pull-down DE/RE: SP3485 en recepcion durante reset y arranque (IO4 es strapping)")
r("R50", "20k", V3, "RS485_A", note="Polarizacion fail-safe")
r("R51", "20k", "RS485_B", GND, note="Polarizacion fail-safe")
r("R52", "120R", "RS485_A", "RS485_T")
add("JP50", ("Jumper", "SolderJumper_2_Open"), "TERM 120R", FP_SJ2,
    {"1": "RS485_T", "2": "RS485_B"})
add("J5", ("Connector", "Screw_Terminal_01x03"), "RS485 A B GND", FP_TB3,
    {"1": "RS485_A", "2": "RS485_B", "3": GND})

# ---------------- RS232 (fuera de GPIO9/10) ----------------
add("U9", ("Interface_UART", "MAX3232"), "MAX3232ESE+T",
    "Package_SO:SOIC-16_3.9x9.9mm_P1.27mm",
    {"16": V3, "15": GND, "1": "C1P", "3": "C1N", "4": "C2P", "5": "C2N", "2": "VSP",
     "6": "VSN", "11": "RS232_TX", "14": "RS232_TXO", "13": "RS232_RXI",
     "12": "RS232_RX", "10": GND})
c("C60", "100n", "C1P", "C1N", lcsc="C49678")
c("C61", "100n", "C2P", "C2N", lcsc="C49678")
c("C62", "100n", "VSP", GND, lcsc="C49678")
c("C63", "100n", "VSN", GND, lcsc="C49678")
c("C64", "100n", V3, GND, lcsc="C49678")
add("J6", ("Connector", "Screw_Terminal_01x03"), "RS232 TX RX GND", FP_TB3,
    {"1": "RS232_TXO", "2": "RS232_RXI", "3": GND})

# ---------------- Puntos de prueba y mecanica ----------------
for i, net in enumerate(["VIN", V5, V3, GND, "U0TXD", "U0RXD", "IO0", "EN"], 1):
    add("TP%d" % i, ("Connector", "TestPoint"), net, FP_TP, {"1": net}, "", "Punto de prueba")
for i in (1, 2, 4):  # H3 se quitó en el ruteo (H4 conserva su nombre)
    add("H%d" % i, ("Mechanical", "MountingHole"), "M3", FP_MH, {}, "", "")

ESP32_PINS = [
    ("IO18", "SPI_SCK", "SCK compartido RTD1/RTD2 (VSPI)"),
    ("IO23", "SPI_MOSI", "MOSI compartido"),
    ("IO19", "SPI_MISO", "MISO compartido"),
    ("IO25", "RTD1_CS", "antes GPIO2"),
    ("IO26", "RTD2_CS", "antes GPIO5"),
    ("IO34", "DRDY1", "nuevo (solo entrada)"),
    ("IO35", "DRDY2", "nuevo (solo entrada)"),
    ("IO16", "RS485_RO", "igual"),
    ("IO17", "RS485_DI", "igual"),
    ("IO4", "RS485_DE", "igual"),
    ("IO27", "RS232_RX", "antes GPIO9/10 (flash)"),
    ("IO33", "RS232_TX", "antes GPIO9/10 (flash)"),
    ("IO2", "LED_STAT", "antes GPIO15"),
    ("IO0", "BOOT", "pulsador + auto-reset"),
    ("IO1/IO3", "U0TXD/U0RXD", "CP2102N"),
    ("Libres", "IO12, IO13, IO14, IO15, IO21, IO22, IO32, IO36, IO39", "sin conectar"),
]
