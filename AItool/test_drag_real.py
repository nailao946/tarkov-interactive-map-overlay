# -*- coding: utf-8 -*-
"""端到端验证：解锁后真的能用鼠标把小地图拖走（模拟真实鼠标输入）。

会短暂移动一次鼠标指针（约 1 秒），测试完自动复位指针位置。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.join(HERE, '..', 'Project')
sys.path.insert(0, PROJ)

from minimap_overlay import (LayeredMinimap, WM_NCHITTEST, HTCAPTION,
                             HTTRANSPARENT, GWL_EXSTYLE,
                             WS_EX_TRANSPARENT)  # noqa: E402

u32 = ctypes.windll.user32
u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_ssize_t
u32.WindowFromPoint.argtypes = [wt.POINT]
u32.WindowFromPoint.restype = wt.HWND
u32.GetClassNameW.argtypes = [wt.HWND, ctypes.c_wchar_p, ctypes.c_int]

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004


def rect(hwnd):
    r = wt.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top


def classname(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    u32.GetClassNameW(hwnd, buf, 128)
    return buf.value


def main():
    got = []
    mm = LayeredMinimap(assets_dir=os.path.join(PROJ, 'assets'),
                        data_dir=os.path.join(PROJ, 'data'),
                        on_offset_change=lambda dx, dy: got.append((dx, dy)))
    mm._dbg = []
    ui = {'map_id': '56f40101d2720b2a4d8b45d6', 'floor': '1', 'zoom': 1.0,
          'filters': {}, 'show_marker_names': False,
          'loot_containers': [], 'loot_loose': []}
    cfg = {'visible': True, 'scale': 1.0, 'shape': 'square', 'position': 'tr',
           'boss_row': True, 'locked': False, 'offset_x': 0, 'offset_y': 0}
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
    time.sleep(0.3)

    hwnd = mm.hwnd
    # 命中测试：解锁必须是 HTCAPTION（交给系统拖动），锁定必须是穿透
    assert mm._wndproc(hwnd, WM_NCHITTEST, 0, 0) == HTCAPTION, '解锁未返回 HTCAPTION'
    mm.locked = True
    assert mm._wndproc(hwnd, WM_NCHITTEST, 0, 0) == HTTRANSPARENT, '锁定未返回穿透'
    mm.locked = False
    mm._applied_lock = None      # 强制下一帧重新同步扩展样式，避免测试自己制造竞态
    time.sleep(0.3)
    ex = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    assert not ex & WS_EX_TRANSPARENT, '恢复解锁后仍是穿透，鼠标会被漏掉'
    print('WM_NCHITTEST 解锁=HTCAPTION / 锁定=HTTRANSPARENT ✔')

    x, y = rect(hwnd)
    cx, cy = x + 160, y + 160
    pt = wt.POINT(cx, cy)
    under = u32.WindowFromPoint(pt)
    print('窗口类=%s 光标下窗口=%s(%s) 自身=%s' %
          (classname(hwnd), under, classname(under), hwnd))
    if under != hwnd:
        print('SKIP: 光标下不是测试窗口（可能被别的置顶窗口盖住），跳过鼠标模拟')
        mm.stop()
        return 0

    old = wt.POINT()
    u32.GetCursorPos(ctypes.byref(old))
    try:
        u32.SetCursorPos(cx, cy)
        time.sleep(0.1)
        u32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        for i in range(1, 9):
            u32.SetCursorPos(cx - 15 * i, cy + 10 * i)
            time.sleep(0.03)
        time.sleep(0.15)
        u32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.4)
    finally:
        u32.SetCursorPos(old.x, old.y)

    nx, ny = rect(hwnd)
    dx, dy = nx - x, ny - y
    print('窗口消息: %s' % [(hex(m), wp) for m, wp, _lp in mm._dbg[:25]])
    print('拖动后位移: (%d, %d) 目标大致=(-120, +80)' % (dx, dy))
    print('落点回调:', got[-1] if got else None)
    assert dx < -40 and dy > 30, '窗口没被鼠标拖动：(%d, %d)' % (dx, dy)
    assert got, '拖动结束后没有回调写回偏移'
    assert abs(got[-1][0] - dx) <= 4 and abs(got[-1][1] - dy) <= 4, '回调偏移与位移不符'
    print('真实鼠标拖动 + 偏移持久化 ✔')
    time.sleep(0.9)
    sx, sy = rect(hwnd)
    assert (sx, sy) == (nx, ny), '松手后被渲染循环弹回原位: %s -> %s' % ((nx, ny), (sx, sy))
    print('松手后 0.9s 位置稳定 ✔')
    mm.stop()
    time.sleep(0.3)
    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
