# -*- coding: utf-8 -*-
import re
p = 'C:/Users/nelbl/Desktop/HS/ui.py'
s = open(p, encoding='utf-8').read()
lines = s.splitlines()
out = []
for i, line in enumerate(lines, 1):
    for m in re.finditer(r'"([^"\u0000-\u007f]*)"', line):
        out.append((i, m.group(0)))
with open('C:/Users/nelbl/Desktop/HS/glyphs.txt', 'w', encoding='utf-8') as f:
    for i, g in out:
        f.write(f"{i} {g}\n")
print('count', len(out))