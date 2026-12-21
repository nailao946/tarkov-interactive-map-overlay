# -*- coding: utf-8 -*-
"""冒烟测试：分层小地图的锁定/穿透与位置偏移是否真的落到了窗口上。

不弹鼠标、不依赖游戏：直接起一个 LayeredMinimap，推一帧地图，
然后用 GetWindowRect / GetWindowLongW 验证四件事：
  1. 窗口出现在「角点 + 偏移」的位置；
  2. 改偏移后窗口跟着动（而且不会被下一帧弹回角点）；
  3. locked=True 时带 WS_EX_TRANSPARENT（穿透），False 时没有；
  4. 模拟拖动（直接 SetWindowPos 挪窗 + 回调）能反算出偏移。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.join(HERE, '..', 'Project')
sys.path.insert(0, PROJ)

from minimap_overlay import LayeredMinimap, GWL_EXSTYLE, WS_EX_TRANSPARENT  # noqa: E402

u32 = ctypes.windll.user32
u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_ssize_t

MAP_ID = '56f40101d2720b2a4d8b45d6'
FLOOR = '1'
got = []


def rect(hwnd):
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def main():
    mm = LayeredMinimap(assets_dir=os.path.join(PROJ, 'assets'),
                        data_dir=os.path.join(PROJ, 'data'),
                        on_offset_change=lambda dx, dy: got.append((dx, dy)))
    ui = {'map_id': MAP_ID, 'floor': FLOOR, 'zoom': 1.0, 'filters': {},
          'show_marker_names': False, 'loot_containers': [], 'loot_loose': []}
    cfg = {'visible': True, 'scale': 1.0, 'shape': 'square', 'position': 'tr',
           'boss_row': True, 'locked': True, 'offset_x': 0, 'offset_y': 0}
    mm.update_state(ui, None, cfg)
    if not mm.start():
        print('FAIL: 窗口线程没起来')
        return 1
    for _ in range(60):
        if mm.hwnd and mm.stats['render_count'] > 0:
            break
        time.sleep(0.05)
    if not mm.hwnd:
        print('FAIL: 没拿到 hwnd')
        return 1

    sw = u32.GetSystemMetrics(0)
    size = int(320 * 1.0)
    x, y, w, h = rect(mm.hwnd)
    print('初始: %s 期望角点=%s 尺寸=%s' % ((x, y), (sw - size, 0), (w, h)))
    assert abs(x - (sw - size)) <= 2 and abs(y - 0) <= 2, '初始没贴到右上角'
    assert abs(w - size) <= 2 and abs(h - size) <= 2, '窗口尺寸不对'

    ex = u32.GetWindowLongW(mm.hwnd, GWL_EXSTYLE)
    assert ex & WS_EX_TRANSPARENT, 'locked=True 时应该是穿透的'
    print('锁定态 exstyle=0x%x 含 WS_EX_TRANSPARENT ✔' % ex)

    # 解锁 → 必须去掉穿透，否则鼠标永远点不到，拖动就是“没用”
    cfg['locked'] = False
    mm.update_state(ui, None, cfg)
    for _ in range(40):
        ex = u32.GetWindowLongW(mm.hwnd, GWL_EXSTYLE)
        if not ex & WS_EX_TRANSPARENT:
            break
        time.sleep(0.05)
    assert not ex & WS_EX_TRANSPARENT, '解锁后仍在穿透，拖不动'
    print('解锁态 exstyle=0x%x 已去掉 WS_EX_TRANSPARENT ✔' % ex)

    # 偏移：往左下挪
    cfg['offset_x'] = -120
    cfg['offset_y'] = 90
    mm.update_state(ui, None, cfg)
    for _ in range(40):
        x, y, _w, _h = rect(mm.hwnd)
        if abs(x - (sw - size - 120)) <= 2 and abs(y - 90) <= 2:
            break
        time.sleep(0.05)
    print('偏移后: %s 期望=(%d, 90)' % ((x, y), sw - size - 120))
    assert abs(x - (sw - size - 120)) <= 2 and abs(y - 90) <= 2, '偏移没生效'

    # 再等几十帧，确认不会被渲染循环弹回角点
    time.sleep(0.8)
    x2, y2, _w, _h = rect(mm.hwnd)
    assert (x2, y2) == (x, y), '偏移被渲染循环覆盖了: %s -> %s' % ((x, y), (x2, y2))
    print('静置 0.8s 位置稳定 ✔')

    # 模拟“拖动落点 → 反算偏移”：挪窗，再触发一次拖拽收尾
    anchor = mm._anchor
    u32.SetWindowPos(mm.hwnd, -1, 300, 200, size, size, 0)
    time.sleep(0.1)
    mm._commit_drag(mm.hwnd)
    exp = (300 - anchor[0], 200 - anchor[1])
    print('拖动换算偏移: %s 期望=%s' % (got[-1] if got else None, exp))
    assert got and got[-1] == exp, '拖动反算偏移不对'
    assert (mm.offset_x, mm.offset_y) == exp, '本地偏移没同步'
    print('拖动落点反算 ✔')

    mm.stop()
    time.sleep(0.4)
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
