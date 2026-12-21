import os
import sys

PROJ = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'Project')
sys.path.insert(0, PROJ)

import app  # noqa: E402

name = sys.argv[1] if len(sys.argv) > 1 else None
if name:
    coords = app.parse_screenshot_name(name)
    print('coords', coords)
    for mid, label in [('653e6760052c01c1c805532f', '中心区'),
                       ('56f40101d2720b2a4d8b45d6', '海关'),
                       ('5704e4dad2720bb55b8b4567', '灯塔')]:
        cal = app.LOCATOR_CONFIGS[mid]
        print('%-6s floor=%s' % (label, app.floor_from_height(
            cal, coords['y'], coords['x'], coords['z'])))
