# -*- coding: utf-8 -*-
"""对照实验：同一套压测分别跑「修复前 / 修复后」的小地图模块，确认未响应与句柄情况。

两个版本必须跑在独立进程里（它们都会注册同名窗口类、并共享 user32 的 argtypes）。

用法：python AItool/compare_old_minimap.py [秒数]
"""
import importlib.util
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'Project'))
sys.path.insert(0, HERE)

SMTO_ABORTIFHUNG = 0x0002


def _load(which):
    if which == 'new':
        import minimap_overlay
        return minimap_overlay
    path = os.path.join(HERE, '_backup_20261201', 'minimap_overlay.py')
    spec = importlib.util.spec_from_file_location('old_minimap', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_one(which, seconds):
    import ctypes
    from stress_minimap import gdi_count, is_hung

    mod = _load(which)
    mm = mod.LayeredMinimap(os.path.join(ROOT, 'Project', 'assets'),
                            os.path.join(ROOT, 'Project', 'data'))
    ui = {'map_id': '56f40101d2720b2a4d8b45d6', 'floor': '1', 'zoom': 1.0,
          'filters': {}, 'loot_containers': [], 'loot_loose': []}
    mm.update_state(ui, None, {'visible': True, 'scale': 1.0,
                               'shape': 'square', 'position': 'tr'})
    mm.start()
    t0 = time.time()
    while not mm.hwnd and time.time() - t0 < 5:
        time.sleep(0.05)
    if not mm.hwnd:
        print('WINDOW_FAIL')
        return 1
    time.sleep(0.3)
    g0, u0 = gdi_count()
    hwnd = mm.hwnd
    start = time.time()
    hung_seen = False
    frames = 0
    # 持续改变缩放，强制每帧重绘
    while time.time() - start < seconds:
        zoom = 1.0 + ((time.time() - start) % 4) * 0.25
        mm.update_state(ui, None, {'visible': True,
                                   'scale': 1.0 + (zoom - 1.0) * 0.5,
                                   'shape': 'square', 'position': 'tr'})
        time.sleep(0.02)
        if is_hung(hwnd):
            hung_seen = True
    g1, u1 = gdi_count()
    frames = mm.stats.get('render_count', 0)
    print('RESULT hung=%s frames=%d gdi=%d->%d user=%d->%d alive=%s errors=%d' % (
        'yes' if hung_seen else 'no', frames, g0, g1, u0, u1,
        mm.is_alive(), mm.stats.get('errors', 0)))
    mm.stop()
    return 0


def main():
    if len(sys.argv) > 2 and sys.argv[1] in ('old', 'new'):
        return run_one(sys.argv[1], float(sys.argv[2]))
    seconds = sys.argv[1] if len(sys.argv) > 1 else '10'
    py = sys.executable
    for which, label in (('old', '修复前（Edge 时代的逐帧创建 GDI，无消息泵）'),
                         ('new', '修复后（复用 DIB + 消息泵 + LRU 缓存）')):
        print('=== %s' % label)
        out = subprocess.run([py, os.path.abspath(__file__), which, seconds],
                             capture_output=True, text=True, encoding='utf-8',
                             errors='replace')
        lines = [l for l in (out.stdout or '').splitlines() if l.strip()]
        ok = False
        for line in lines:
            if line.startswith('RESULT') or line.startswith('WINDOW_FAIL'):
                print('  ' + line)
                ok = True
        if not ok:
            print('  （没有结果）')
            print((out.stdout or '')[-800:])
            print((out.stderr or '')[-800:])
    return 0


if __name__ == '__main__':
    sys.exit(main())
