import json
import os
import re
import glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
cal = json.load(open(os.path.join(ROOT, 'Project', 'data', 'locator_configs.json'),
                    encoding='utf-8'))['5704e4dad2720bb55b8b4567']
ax, az = cal['xFromX'], cal.get('xFromZ', 0)
bx, bz = cal.get('yFromX', 0), cal['yFromZ']
ox, oy = cal['originX'], cal['originY']
W, H = 1100, 1700
d = r"D:\Game\TKF\Escape from Tarkov\Logs\log_2026.12.01_13-11-48_1.3.5.1.48982"
f = glob.glob(os.path.join(d, '*aiData_000.log'))[0]
pat = re.compile(r'role:(\w+).*?pos:\s*\(\s*([-\d.]+),\s*([-\d.]+),\s*([-\d.]+)\s*\)')
n = out = 0
for line in open(f, encoding='utf-8', errors='replace'):
    if 'Bot activate' not in line:
        continue
    m = pat.search(line)
    if not m:
        continue
    role = m.group(1)
    x, y, z = float(m.group(2)), float(m.group(3)), float(m.group(4))
    px = ox + x * ax + z * az
    py = oy + x * bx + z * bz
    inside = 0 <= px <= W and 0 <= py <= H
    n += 1
    if not inside:
        out += 1
    print('%-12s world(%8.2f,%6.2f,%9.2f) -> px(%7.1f,%7.1f) %s'
          % (role, x, y, z, px, py, 'OK' if inside else 'OUT'))
print('total', n, 'outside', out)
