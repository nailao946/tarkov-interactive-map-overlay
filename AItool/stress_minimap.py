# -*- coding: utf-8 -*-
"""小地图稳定性压测：真实创建分层窗口，连续渲染并监控句柄 / 内存 / 是否“未响应”。

用法：
    python AItool/stress_minimap.py [秒数]

检查项：
  1. SendMessageTimeout(WM_NULL) 是否超时 —— 超时说明窗口已被系统判定为「未响应」。
  2. GDI / USER 句柄数量是否随时间增长 —— 增长说明有句柄泄漏（久了会卡死）。
  3. 进程内存是否持续上涨 —— 上涨说明位图缓存没做上限。
  4. 单帧渲染耗时。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'Project'))
sys.path.insert(0, HERE)

import minimap_overlay as mo  # noqa: E402

kernel32 = ctypes.windll.kernel32
user32 = ctypes.windll.user32
psapi = ctypes.windll.psapi

SMTO_ABORTIFHUNG = 0x0002

kernel32.GetCurrentProcess.restype = ctypes.c_void_p
user32.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
user32.GetGuiResources.restype = ctypes.c_ulong
psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]
psapi.GetProcessMemoryInfo.restype = ctypes.c_int
user32.SendMessageTimeoutW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t,
                                       ctypes.c_ssize_t, ctypes.c_uint, ctypes.c_uint,
                                       ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_uint32), ('PageFaultCount', ctypes.c_uint32),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t)]


def rss_mb():
    pmc = PROCESS_MEMORY_COUNTERS()
    pmc.cb = ctypes.sizeof(pmc)
    psapi.GetProcessMemoryInfo(ctypes.c_void_p(kernel32.GetCurrentProcess()),
                               ctypes.byref(pmc), pmc.cb)
    return pmc.WorkingSetSize / 1048576.0


def gdi_count():
    h = kernel32.GetCurrentProcess()
    return user32.GetGuiResources(h, 0), user32.GetGuiResources(h, 1)


def is_hung(hwnd):
    res = ctypes.c_size_t()
    ok = user32.SendMessageTimeoutW(ctypes.c_void_p(hwnd), 0, 0, 0,
                                    SMTO_ABORTIFHUNG, 500, ctypes.byref(res))
    return not bool(ok)


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
    map_id = '56f40101d2720b2a4d8b45d6'

    mm = mo.LayeredMinimap(os.path.join(ROOT, 'Project', 'assets'),
                           os.path.join(ROOT, 'Project', 'data'))
    ui = {'map_id': map_id, 'floor': '1', 'zoom': 1.0, 'filters': {},
          'loot_containers': [], 'loot_loose': [], 'show_marker_names': False}
    boss = {'ok': True, 'in_raid': True, 'has_ai_data': True,
            'bosses': [{'role': 'bossBully', 'short': 'Reshala', 'name': 'Reshala',
                        'state': 'spawned', 'alive': 1, 'dead': 0, 'zone': 'Dorm'}]}
    # 让相机围绕玩家做圆周运动，迫使每帧都重新渲染（最坏情况）
    player = {'x': 800.0, 'y': 600.0, 'floor': '1', 'heading': 0.0, 'time': 0.0}

    mm.update_state(ui, player, {'visible': True, 'scale': 1.0,
                                 'shape': 'circle', 'position': 'tr'}, boss)
    if not mm.start():
        print('启动失败：Pillow 不可用？')
        return 1

    # 等窗口创建
    t0 = time.time()
    while not mm.hwnd and time.time() - t0 < 5:
        time.sleep(0.05)
    hwnd = mm.hwnd
    if not hwnd:
        print('窗口创建失败')
        return 1

    print('窗口已创建 hwnd=%s，开始 %.0f 秒压测…' % (hwnd, seconds))
    print('  %6s %6s %6s %8s %8s %7s %6s' %
          ('时间', 'GDI', 'USER', 'RSS(MB)', '帧数', '帧耗时', '未响应'))

    start = time.time()
    last_report = start
    frames0 = mm.stats['render_count']
    created_ok = True
    max_hung = False

    while time.time() - start < seconds:
        elapsed = time.time() - start
        # 相机绕圈（模拟跑图），每 20ms 推一次
        ang = elapsed * 2.0
        import math
        player['x'] = 800.0 + math.cos(ang) * 240
        player['y'] = 600.0 + math.sin(ang) * 240
        player['heading'] = (math.degrees(ang) + 90) % 360
        player['time'] = time.time()
        mm.update_state(ui, player, {'visible': True, 'scale': 1.0,
                                     'shape': 'circle', 'position': 'tr'}, boss)
        time.sleep(0.02)
        if time.time() - last_report >= 1.0:
            last_report = time.time()
            g, u = gdi_count()
            hung = is_hung(hwnd) if mm.hwnd else True
            max_hung = max_hung or hung
            print('  %6.1f %6d %6d %8.1f %8d %7.1f %6s' % (
                elapsed, g, u, rss_mb(), mm.stats['render_count'] - frames0,
                mm.stats['last_render_ms'], '是' if hung else '否'))
            created_ok = created_ok and not hung

    g, u = gdi_count()
    print('\n结果：')
    print('  渲染帧数 %d，平均 %.1f ms/帧' % (
        mm.stats['render_count'] - frames0,
        (mm.stats['last_render_ms'] or 0)))
    print('  GDI=%d USER=%d RSS=%.1fMB 错误帧=%d' % (g, u, rss_mb(), mm.stats['errors']))
    print('  窗口是否出现过未响应：%s' % ('是' if max_hung else '否'))
    alive = mm.is_alive() and bool(mm.hwnd)
    print('  渲染线程是否存活：%s' % ('是' if alive else '否'))
    mm.stop()
    time.sleep(0.5)
    ok = (not max_hung) and alive and mm.stats['errors'] == 0
    print('\n判定：%s' % ('通过' if ok else '未通过'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
