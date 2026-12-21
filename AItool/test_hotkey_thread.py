# -*- coding: utf-8 -*-
"""诊断：RegisterHotKey(NULL, ...) 的 WM_HOTKEY 到底投给了哪个线程。

结论用来定位「全局快捷键全都没反应」：注册在主线程、消息循环却在 HotkeyListener
子线程里 GetMessage —— 消息进了主线程队列，但主线程只 time.sleep，永远没人取。
"""
import ctypes
import ctypes.wintypes as wt
import sys
import threading
import time

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
VK_CONTROL, VK_SHIFT, VK_F9 = 0x11, 0x10, 0x78
MOD_CONTROL, MOD_SHIFT = 0x2, 0x4
KEYEVENTF_KEYUP = 0x0002
HID = 9911


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', ctypes.c_ushort), ('wScan', ctypes.c_ushort),
                ('dwFlags', ctypes.c_ulong), ('time', ctypes.c_ulong),
                ('dwExtraInfo', ctypes.c_size_t)]


class INPUTUNION(ctypes.Union):
    _fields_ = [('ki', KEYBDINPUT), ('pad', ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [('type', ctypes.c_ulong), ('u', INPUTUNION)]


def tap(vk, up=False, ext=False):
    """方向键等扩展键必须带 KEYEVENTF_EXTENDEDKEY，否则热键匹配不上。"""
    inp = INPUT()
    inp.type = 1
    inp.u.ki.wVk = vk
    inp.u.ki.dwFlags = (KEYEVENTF_KEYUP if up else 0) | (0x0001 if ext else 0)
    u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def fire_hotkey():
    tap(VK_CONTROL)
    tap(VK_SHIFT)
    tap(VK_F9)
    time.sleep(0.05)
    tap(VK_F9, True)
    tap(VK_SHIFT, True)
    tap(VK_CONTROL, True)


def pump(deadline, seen, thread_name):
    """用 PeekMessage 轮询，避免 GetMessage 阻塞导致测试挂死。"""
    msg = wt.MSG()
    while time.time() < deadline:
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            if msg.message == WM_HOTKEY:
                seen.append((thread_name, msg.wParam, time.time()))
        time.sleep(0.01)


def cleanup():
    u32.UnregisterHotKey(None, HID)


def main():
    results = {}

    # --- A: 现有实现：主线程注册，子线程收消息 ---
    cleanup()
    ok = u32.RegisterHotKey(None, HID, MOD_CONTROL | MOD_SHIFT, VK_F9)
    print('A 主线程注册 RegisterHotKey ->', bool(ok), 'err=', k32.GetLastError())
    seen_a = []
    ta = threading.Thread(target=pump, args=(time.time() + 1.2, seen_a, 'worker'), daemon=True)
    ta.start()
    time.sleep(0.15)
    fire_hotkey()
    # 同时在主线程也泵一下，验证消息其实到了主线程队列
    msg = wt.MSG()
    main_seen = []
    end = time.time() + 0.6
    while time.time() < end:
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            if msg.message == WM_HOTKEY:
                main_seen.append(msg.wParam)
        time.sleep(0.01)
    ta.join()
    print('A 子线程收到:', seen_a, ' 主线程收到:', main_seen)
    results['current_broken'] = not seen_a and bool(main_seen)
    cleanup()

    # --- B: 修复方案：注册与消息泵放同一个线程 ---
    seen_b = []
    ready = threading.Event()

    def worker():
        ok2 = u32.RegisterHotKey(None, HID, MOD_CONTROL | MOD_SHIFT, VK_F9)
        print('B 子线程注册 RegisterHotKey ->', bool(ok2), 'err=', k32.GetLastError())
        ready.set()
        pump(time.time() + 1.2, seen_b, 'worker')
        cleanup()

    tb = threading.Thread(target=worker, daemon=True)
    tb.start()
    ready.wait(2)
    time.sleep(0.15)
    fire_hotkey()
    tb.join()
    print('B 子线程收到:', seen_b)
    results['fixed_works'] = bool(seen_b)
    cleanup()

    print('结论: 现有实现子线程收不到=%s，同线程注册能收到=%s' %
          (results['current_broken'], results['fixed_works']))
    return 0 if results['fixed_works'] else 1


if __name__ == '__main__':
    sys.exit(main())
