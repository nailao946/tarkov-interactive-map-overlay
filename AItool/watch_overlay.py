# -*- coding: utf-8 -*-
"""从外部监控悬浮小地图窗口：是否“未响应”、GDI/USER 句柄、内存、CPU。

用法：
    python AItool/watch_overlay.py [秒数] [采样间隔]

它不依赖本程序的任何内部接口，直接找窗口标题 `TarkovOverlay`，
可以挂着跑很久来验证“用久了会不会卡死”。
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32
psapi = ctypes.windll.psapi

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SMTO_ABORTIFHUNG = 0x0002

u32.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
u32.GetGuiResources.restype = ctypes.c_ulong
u32.SendMessageTimeoutW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t,
                                    ctypes.c_ssize_t, ctypes.c_uint, ctypes.c_uint,
                                    ctypes.POINTER(ctypes.c_size_t)]
u32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
k32.OpenProcess.argtypes = [ctypes.c_ulong, wt.BOOL, wt.DWORD]
k32.OpenProcess.restype = ctypes.c_void_p
k32.CloseHandle.argtypes = [ctypes.c_void_p]
psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong]


class PMC(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_uint32), ('PageFaultCount', ctypes.c_uint32),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('WorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t)]


def find_overlay():
    return u32.FindWindowW(None, 'TarkovOverlay')


def hung(hwnd):
    res = ctypes.c_size_t()
    ok = u32.SendMessageTimeoutW(ctypes.c_void_p(hwnd), 0, 0, 0,
                                 SMTO_ABORTIFHUNG, 600, ctypes.byref(res))
    return not bool(ok)


def sample(hwnd):
    pid = wt.DWORD()
    u32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    gdi = user = 0
    rss = 0.0
    if h:
        gdi = u32.GetGuiResources(ctypes.c_void_p(h), 0)
        user = u32.GetGuiResources(ctypes.c_void_p(h), 1)
        pmc = PMC()
        pmc.cb = ctypes.sizeof(pmc)
        if psapi.GetProcessMemoryInfo(ctypes.c_void_p(h), ctypes.byref(pmc), pmc.cb):
            rss = pmc.WorkingSetSize / 1048576.0
        k32.CloseHandle(ctypes.c_void_p(h))
    return pid.value, gdi, user, rss


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    interval = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
    hwnd = find_overlay()
    if not hwnd:
        print('没找到悬浮小地图窗口（TarkovOverlay），请先启动程序。')
        return 1
    _, g0, u0, r0 = sample(hwnd)
    print('窗口 %s，开始监控 %.0f 秒' % (hwnd, seconds))
    print('  %6s %6s %6s %9s %6s' % ('时间', 'GDI', 'USER', 'RSS(MB)', '未响应'))
    start = time.time()
    last = start
    bad = 0
    g_max = g0
    while time.time() - start < seconds:
        time.sleep(min(interval, max(0.2, seconds - (time.time() - start))))
        if time.time() - last < interval:
            continue
        last = time.time()
        if u32.IsWindow(ctypes.c_void_p(hwnd)) == 0:
            print('  窗口已关闭')
            break
        pid, g, u, r = sample(hwnd)
        h = hung(hwnd)
        bad += 1 if h else 0
        g_max = max(g_max, g)
        print('  %6.1f %6d %6d %9.1f %6s' % (time.time() - start, g, u, r,
                                             '是' if h else '否'))
    _, g1, u1, r1 = sample(hwnd)
    print('\n结果：GDI %d→%d（峰值 %d） USER %d→%d  RSS %.1f→%.1fMB  未响应次数 %d' % (
        g0, g1, g_max, u0, u1, r0, r1, bad))
    ok = bad == 0 and (g1 - g0) <= 5
    print('判定：%s' % ('通过（无未响应、句柄稳定）' if ok else '需要关注'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
