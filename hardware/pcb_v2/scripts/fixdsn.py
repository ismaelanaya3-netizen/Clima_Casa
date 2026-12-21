"""Mueve las redes de potencia a la clase Power (0.6 mm) en el DSN exportado por KiCad 7."""
import re
import sys

P = ["GND", "+3V3", "+5V", "5V_BUCK", "VIN", "VIN_F", "VIN_RAW", "VBUS", "SW"]
s = open(sys.argv[1]).read()
m = re.search(r'\(class kicad_default ""(.*?)\(circuit', s, re.S)
nets = [n for n in m.group(1).split() if n not in P]
lines, cur = [], ''
for n in nets:
    if len(cur) + len(n) > 70:
        lines.append(cur)
        cur = ''
    cur += ' ' + n
lines.append(cur)
s = s[:m.start(1)] + '\n'.join(lines) + '\n      ' + s[m.end(1):]
s = s.replace('(class Power\n', '(class Power ' + ' '.join(P) + '\n')
open(sys.argv[2], 'w').write(s)
