# -*- coding: utf-8 -*-
"""
真·透明悬浮小地图（Win32 分层窗口 + Pillow 逐像素绘制）。

设计要点
--------
* WS_EX_LAYERED + UpdateLayeredWindow 把带 alpha 的位图直接贴到屏幕，
  alpha=0 的像素完全看穿下方窗口 —— 真正的 overlay，而不是“透明窗口”。
* WS_POPUP 无边框 + WS_EX_TOOLWINDOW 不进 Alt+Tab + WS_EX_TRANSPARENT 鼠标穿透
  + WS_EX_NOACTIVATE 不抢焦点 + HWND_TOPMOST 始终置顶。
* 稳定性（长时间使用不卡死）：
  1. 每帧泵一次窗口消息（PeekMessage/DispatchMessage）。分层窗口没有消息循环时，
     Windows 5 秒后就会把它标成「未响应」并挂上幽灵窗口。
  2. GDI 资源复用：内存 DC + DIB Section 只在尺寸变化时重建，不再每帧创建/销毁，
     避免句柄泄漏把进程拖死。
  3. 渲染按需：内容没变就完全不画；移动时最多 32 帧，静止时几乎不占 CPU。
  4. 地图位图 / 缩放结果 / 图标都做 LRU 缓存，长时间切图不会无限吃内存。
  5. 任何一帧异常都不会中断循环，连续失败会自动重建窗口。

依赖：PIL（Pillow）。若 Pillow 缺失则本功能静默禁用，不影响主程序。
"""
import ctypes
import ctypes.wintypes as wt
import math
import os
import threading
import time
from collections import OrderedDict

try:
    from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageFilter
    _HAS_PIL = True
except Exception:
    _HAS_PIL = False

# 这些标记代表“固定威胁”，不跟楼层走：不管当前看第几层都要显示出来
# （狙击手 Scav 站在楼顶/高层，玩家在一楼照样需要知道它在哪）
NO_FLOOR_KEYWORDS = ('狙击', 'sniper', 'marksman', '射手')


def is_no_floor_marker(marker):
    """狙击手一类的标记不分楼层显示。"""
    if not marker:
        return False
    if marker.get('no_floor'):
        return True
    blob = '%s %s' % (marker.get('category_path') or '',
                      marker.get('category') or '')
    blob = blob.lower()
    return any(k in blob for k in NO_FLOOR_KEYWORDS)

# ---------- Win32 常量 ----------
WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_QUIT = 0x0012
PM_REMOVE = 0x0001
WM_MOVE = 0x0003
WM_SETCURSOR = 0x0020
WM_NCHITTEST = 0x0084
WM_ENTERSIZEMOVE = 0x0231
WM_EXITSIZEMOVE = 0x0232
GWL_EXSTYLE = -20
HTTRANSPARENT = -1
HTCAPTION = 2
IDC_SIZEALL = 32644

CONTAINER_GLYPHS = {
    'bank-cash-register': '🏧', 'cash-register': '🧾', 'bank-safe': '🔐', 'safe': '🔐',
    'buried-barrel-cache': '🛢️', 'ground-cache': '📦', 'shturmans-stash': '🗃️',
    'civilian-body': '🧍', 'dead-scav': '☠️', 'pmc-body': '☠️', 'scav-body': '☠️',
    'lab-technician-body': '🧑\u200d🔬', 'drawer': '🗄️', 'duffle-bag': '🎒', 'jacket': '🧥',
    'grenade-box': '🧨', 'medbag': '🩹', 'medcase': '💊', 'medical-supply-crate': '🏥',
    'pc-block': '💻', 'plastic-suitcase': '🧳', 'ration-supply-crate': '🥫',
    'technical-supply-crate': '🔧', 'toolbox': '🧰', 'weapon-box': '🔫',
    'wooden-ammo-box': '📦', 'wooden-crate': '📦',
}

u32 = ctypes.windll.user32
g32 = ctypes.windll.gdi32
k32 = ctypes.windll.kernel32


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [('BlendOp', ctypes.c_ubyte),
                ('BlendFlags', ctypes.c_ubyte),
                ('SourceConstantAlpha', ctypes.c_ubyte),
                ('AlphaFormat', ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', ctypes.c_uint32),
                ('biWidth', ctypes.c_int32),
                ('biHeight', ctypes.c_int32),
                ('biPlanes', ctypes.c_uint16),
                ('biBitCount', ctypes.c_uint16),
                ('biCompression', ctypes.c_uint32),
                ('biSizeImage', ctypes.c_uint32),
                ('biXPelsPerMeter', ctypes.c_int32),
                ('biYPelsPerMeter', ctypes.c_int32),
                ('biClrUsed', ctypes.c_uint32),
                ('biClrImportant', ctypes.c_uint32)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [('bmiHeader', BITMAPINFOHEADER),
                ('bmiColors', ctypes.c_uint32 * 3)]


# WNDPROC 回调在 64 位下必须用指针宽度，避免句柄/参数被截断
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, ctypes.c_uint,
                             wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [('style', ctypes.c_uint),
                ('lpfnWndProc', WNDPROC),
                ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int),
                ('hInstance', ctypes.c_void_p),
                ('hIcon', ctypes.c_void_p),
                ('hCursor', ctypes.c_void_p),
                ('hbrBackground', ctypes.c_void_p),
                ('lpszMenuName', ctypes.c_wchar_p),
                ('lpszClassName', ctypes.c_wchar_p)]


# 显式声明 64 位参数类型，避免 HWND 常量传参高 32 位错乱（错误 1400）
u32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, ctypes.c_uint]
u32.SetWindowPos.restype = wt.BOOL
u32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
    wt.HDC, ctypes.POINTER(wt.POINT), ctypes.c_uint,
    ctypes.POINTER(BLENDFUNCTION), ctypes.c_uint]
u32.UpdateLayeredWindow.restype = wt.BOOL
u32.DefWindowProcW.argtypes = [wt.HWND, ctypes.c_uint, wt.WPARAM, wt.LPARAM]
u32.DefWindowProcW.restype = ctypes.c_ssize_t
u32.CreateWindowExW.restype = wt.HWND
u32.CreateWindowExW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                ctypes.c_uint, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU,
                                wt.HINSTANCE, ctypes.c_void_p]
u32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND,
                             ctypes.c_uint, ctypes.c_uint, ctypes.c_uint]
u32.PeekMessageW.restype = wt.BOOL
u32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
u32.DispatchMessageW.restype = ctypes.c_ssize_t
u32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
u32.TranslateMessage.restype = wt.BOOL
k32.GetModuleHandleW.restype = wt.HINSTANCE
k32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
u32.RegisterClassW.restype = ctypes.c_ushort
u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
g32.CreateCompatibleDC.restype = wt.HDC
g32.CreateCompatibleDC.argtypes = [wt.HDC]
g32.SelectObject.restype = ctypes.c_void_p
g32.CreateDIBSection.restype = wt.HBITMAP
g32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO),
                                 ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
                                 ctypes.c_void_p, ctypes.c_uint]
g32.GdiFlush.restype = wt.BOOL
u32.GetDC.restype = wt.HDC
u32.GetDC.argtypes = [wt.HWND]
u32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
# GDI 句柄都是指针宽度。不声明 argtypes 时 ctypes 会按 c_int 传参，
# 64 位下大句柄会直接抛 OverflowError —— 一旦在“创建后、释放前”抛，
# 每帧都会泄漏一个 DC + 一个位图，几千帧后 GDI 句柄耗尽，小地图就此卡死。
g32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
g32.DeleteObject.argtypes = [wt.HGDIOBJ]
g32.DeleteDC.argtypes = [wt.HDC]
g32.GdiFlush.argtypes = []
u32.DestroyWindow.argtypes = [wt.HWND]
u32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
u32.IsWindow.argtypes = [wt.HWND]
u32.IsWindow.restype = wt.BOOL
u32.GetSystemMetrics.argtypes = [ctypes.c_int]
u32.GetSystemMetrics.restype = ctypes.c_int
u32.PostMessageW.argtypes = [wt.HWND, ctypes.c_uint, wt.WPARAM, wt.LPARAM]
u32.PostQuitMessage.argtypes = [ctypes.c_int]
# 拖动相关：GetWindowLong/SetWindowLong 的返回值是指针宽度，不声明会被截断成 c_int，
# 高 16 位的扩展样式（TOOLWINDOW 等）会丢，窗口就会突然出现在任务栏里。
u32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
u32.GetWindowLongW.restype = ctypes.c_ssize_t
u32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
u32.SetWindowLongW.restype = ctypes.c_ssize_t
u32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
u32.GetWindowRect.restype = wt.BOOL
u32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
u32.LoadCursorW.restype = ctypes.c_void_p
u32.SetCursor.argtypes = [ctypes.c_void_p]
u32.SetCursor.restype = ctypes.c_void_p
u32.SetCapture.argtypes = [wt.HWND]
u32.ReleaseCapture.argtypes = []


# 首领状态配色：绿色=已刷新（还有活着的），红色=计划刷新，灰色=没刷/已清掉
BOSS_COLORS = {
    'spawned': (34, 197, 94),
    'cleared': (120, 132, 148),
    'planned': (239, 68, 68),
    'not_planned': (120, 132, 148),
    'unknown': (96, 108, 124),
    'pmc': (56, 189, 248),
}
# 地图上的首领刷新位置用红点（和状态色无关，避免和撤离点/物资混淆）
BOSS_POINT_COLOR = (239, 68, 68)


class _Surface(object):
    """一块复用的 32 位 DIB 内存位图 + 内存 DC。"""

    def __init__(self):
        self.hdc_screen = None
        self.hdc_mem = None
        self.hbmp = None
        self.old = None
        self.bits = ctypes.c_void_p()
        self.w = 0
        self.h = 0

    def ensure(self, w, h):
        if self.w == w and self.h == h and self.hbmp:
            return True
        self.free()
        self.hdc_screen = u32.GetDC(0)
        if not self.hdc_screen:
            return False
        self.hdc_mem = g32.CreateCompatibleDC(self.hdc_screen)
        if not self.hdc_mem:
            self.free()
            return False
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h   # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        self.bits = ctypes.c_void_p()
        self.hbmp = g32.CreateDIBSection(self.hdc_screen, ctypes.byref(bmi), 0,
                                         ctypes.byref(self.bits), None, 0)
        if not self.hbmp:
            self.free()
            return False
        self.old = g32.SelectObject(self.hdc_mem, self.hbmp)
        self.w = w
        self.h = h
        return True

    def free(self):
        try:
            if self.hdc_mem and self.old:
                g32.SelectObject(self.hdc_mem, self.old)
            if self.hbmp:
                g32.DeleteObject(self.hbmp)
            if self.hdc_mem:
                g32.DeleteDC(self.hdc_mem)
            if self.hdc_screen:
                u32.ReleaseDC(0, self.hdc_screen)
        except Exception:
            pass
        self.hdc_screen = self.hdc_mem = self.hbmp = self.old = None
        self.bits = ctypes.c_void_p()
        self.w = self.h = 0


class LayeredMinimap(object):
    """分层窗口小地图。由 app.py 创建并驱动，状态变化时渲染一帧。"""

    MAX_MAP_CACHE = 2          # 同时缓存几张楼层底图（每张约 12MB RGBA，2 张够切层用）
    MAX_BASE_CACHE = 3         # 裁切+缩放结果（只有窗口大小，很小）

    def __init__(self, assets_dir, data_dir, on_close=None, on_offset_change=None):
        self.assets_dir = assets_dir
        self.data_dir = data_dir
        self.on_close = on_close
        # 拖动结束后回调 (dx, dy)：把偏移写回配置，重启后位置不丢
        self.on_offset_change = on_offset_change
        self.hwnd = None
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._last_start_at = 0.0
        # 当前渲染状态（由 app.py 推送）
        self.ui = {'map_id': None, 'floor': None, 'zoom': 1.0, 'filters': {}}
        self.player = None
        self.boss = None
        self.visible = True
        self.scale = 1.0
        self.shape = 'square'
        self.position = 'tr'
        self.show_boss_row = True
        # 锁定 = 鼠标穿透（不挡游戏点击）；解锁 = 可拖动
        self.locked = True
        self.offset_x = 0          # 相对角点的像素偏移，允许负数（往屏幕里侧挪）
        self.offset_y = 0
        self._applied_lock = None   # 上一次应用到窗口扩展样式上的锁定状态
        self._anchor = (0, 0)       # 角点基准坐标（不含偏移），拖动时用来反算偏移
        self._dragging = False
        self._sizeall_cursor = None
        self._map_cache = OrderedDict()      # (map_id, floor) -> (img, meta)
        self._base_cache = OrderedDict()     # 视口裁切结果 -> (img, px, py)
        self._icon_cache = {}
        self._loot_cache = {}
        self._emoji_cache = {}
        self._fonts = {}
        # 平滑跟随相机
        self._camera_x = None
        self._camera_y = None
        self._camera_heading = 0.0
        self._camera_heading_valid = False
        self._camera_key = None
        self._last_frame_at = None
        self._last_bitmap_sig = None
        self._last_render_at = 0.0
        self._surface = _Surface()
        self._fail_streak = 0
        self.stats = {'render_count': 0, 'last_render_ms': 0.0,
                      'last_push_ms': 0.0, 'last_render_at': 0.0,
                      'map_cache': 0, 'errors': 0}

    # ---------- 数据推送 ----------
    def update_state(self, ui, player, minimap_cfg, boss=None):
        with self._lock:
            self.ui = dict(ui or {})
            self.player = player
            self.boss = boss
            cfg = minimap_cfg or {}
            self.visible = bool(cfg.get('visible', True))
            self.scale = float(cfg.get('scale', 1.0))
            self.shape = cfg.get('shape', 'square')
            self.position = cfg.get('position', 'tr')
            self.show_boss_row = bool(cfg.get('boss_row', True))
            self.locked = bool(cfg.get('locked', True))
            try:
                self.offset_x = int(round(float(cfg.get('offset_x') or 0)))
                self.offset_y = int(round(float(cfg.get('offset_y') or 0)))
            except (TypeError, ValueError):
                self.offset_x = self.offset_y = 0

    def set_offset(self, dx, dy):
        """外部（XY 微调按钮）直接改偏移，下一帧生效。"""
        with self._lock:
            self.offset_x, self.offset_y = int(dx), int(dy)
        self._last_bitmap_sig = None

    # ---------- 窗口生命周期 ----------
    def is_alive(self):
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        if not _HAS_PIL:
            return False
        if self.is_alive():
            return True
        self._stop.clear()
        self._last_start_at = time.time()
        self._thread = threading.Thread(target=self._run, name='minimap-overlay',
                                        daemon=True)
        self._thread.start()
        return True

    def ensure_started(self, retry_seconds=2.0):
        """窗口被系统异常销毁后自动重建，不要求用户重启程序。"""
        if self.is_alive():
            return False
        if time.time() - self._last_start_at < retry_seconds:
            return False
        return self.start()

    def stop(self):
        self._stop.set()
        if self.hwnd:
            try:
                u32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    def _wndproc(self, hwnd, msg, wparam, lparam):
        dbg = getattr(self, '_dbg', None)   # 诊断钩子：只有挂了 mm._dbg 才记录消息
        if dbg is not None and msg in (WM_NCHITTEST, 0x00A1, 0x0201, 0x0202,
                                       WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE, WM_MOVE):
            dbg.append((msg, wparam, lparam))
        # 命中测试：锁定 → 整窗穿透（点不中，游戏照常操作）；
        # 解锁 → 当成标题栏，交给系统自带的拖动逻辑，省掉手写抓取/捕获/回放。
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT if self.locked else HTCAPTION
        if msg == WM_SETCURSOR:
            if not self.locked:
                if self._sizeall_cursor is None:
                    self._sizeall_cursor = u32.LoadCursorW(None, IDC_SIZEALL)
                if self._sizeall_cursor:
                    u32.SetCursor(self._sizeall_cursor)
                return 1
        if msg == WM_ENTERSIZEMOVE:
            self._dragging = not self.locked
            return 0
        if msg == WM_EXITSIZEMOVE:
            if self._dragging:
                self._dragging = False
                self._commit_drag(hwnd)
            return 0
        if msg == WM_CLOSE:
            try:
                u32.DestroyWindow(hwnd)
            except Exception:
                pass
            return 0
        if msg == WM_DESTROY:
            self.hwnd = None
            if self.on_close:
                try:
                    self.on_close()
                except Exception:
                    pass
            return 0
        return u32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _commit_drag(self, hwnd):
        """拖完松手：把窗口落点换算成“相对角点的偏移”并持久化。"""
        try:
            r = wt.RECT()
            if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
                return
            dx = int(r.left - self._anchor[0])
            dy = int(r.top - self._anchor[1])
        except Exception:
            return
        with self._lock:
            self.offset_x, self.offset_y = dx, dy
            cb = self.on_offset_change
        self._last_bitmap_sig = None
        if cb:
            try:
                cb(dx, dy)
            except Exception:
                pass

    def _apply_lock(self, hwnd):
        """把 locked 落到窗口扩展样式上。只在状态变化时调，避免每帧写样式。"""
        if self._applied_lock == self.locked:
            return
        self._applied_lock = self.locked
        try:
            ex = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if self.locked:
                ex |= WS_EX_TRANSPARENT
            else:
                ex &= ~WS_EX_TRANSPARENT
            u32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        except Exception:
            pass
        self._last_bitmap_sig = None

    def _create_window(self):
        h_instance = k32.GetModuleHandleW(None)
        class_name = 'TarkovMiniOverlay'
        # 每次创建前重申一次原型：ctypes 的 argtypes 是进程级共享的，
        # 多个模块（或调试脚本）同时加载时可能被别的结构体定义覆盖。
        u32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        u32.CreateWindowExW.argtypes = [ctypes.c_uint, ctypes.c_wchar_p,
                                        ctypes.c_wchar_p, ctypes.c_uint,
                                        ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int,
                                        wt.HWND, wt.HMENU, wt.HINSTANCE,
                                        ctypes.c_void_p]
        self._wndproc_ref = WNDPROC(self._wndproc)  # 持有引用防 GC
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = h_instance
        wc.hIcon = None
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = class_name
        u32.RegisterClassW(ctypes.byref(wc))
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        return u32.CreateWindowExW(ex, class_name, 'TarkovOverlay', WS_POPUP,
                                   0, 0, 1, 1, None, None, h_instance, None)

    def _pump(self):
        """泵一次窗口消息。缺了它，窗口 5 秒后就会被系统标成「未响应」。"""
        msg = wt.MSG()
        while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
            if msg.message == WM_QUIT:
                return False
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
        return True

    def _run(self):
        hwnd = self._create_window()
        if not hwnd:
            return
        self.hwnd = hwnd
        u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        u32.ShowWindow(hwnd, 5)
        last_visible = None
        min_interval = 1.0 / 32.0
        try:
            while not self._stop.is_set():
                if not self._pump():
                    break
                if not u32.IsWindow(hwnd):
                    break
                with self._lock:
                    ui = dict(self.ui)
                    player = dict(self.player) if self.player else None
                    boss = self.boss
                    visible = self.visible
                    scale = self.scale
                    shape = self.shape
                    position = self.position
                    locked = self.locked
                    offset = (self.offset_x, self.offset_y)
                self._apply_lock(hwnd)
                if visible != last_visible:
                    last_visible = visible
                    if visible:
                        u32.ShowWindow(hwnd, 5)
                        u32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                         SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
                        self._last_bitmap_sig = None
                    else:
                        u32.ShowWindow(hwnd, 0)
                if not visible:
                    self._last_frame_at = None
                    time.sleep(0.15)
                    continue

                now = time.perf_counter()
                if self._last_frame_at is None:
                    dt = 1 / 30.0
                else:
                    dt = min(0.1, max(0.001, now - self._last_frame_at))
                self._last_frame_at = now
                map_id = ui.get('map_id')
                floor = ui.get('floor')
                zoom = float(ui.get('zoom') or 1.0)
                camera_key = (map_id, str(floor), round(zoom, 3), scale, shape, position)
                if camera_key != self._camera_key:
                    self._camera_key = camera_key
                    self._camera_x = self._camera_y = None
                    self._camera_heading = 0.0
                    self._camera_heading_valid = False
                    self._last_bitmap_sig = None

                has_player = bool(player and str(player.get('floor')) == str(floor))
                moving = False
                if has_player:
                    try:
                        tx, ty = float(player.get('x')), float(player.get('y'))
                        raw_heading = player.get('heading')
                        has_heading = (raw_heading is not None and
                                       math.isfinite(float(raw_heading)))
                        target_heading = float(raw_heading) if has_heading else 0.0
                    except (TypeError, ValueError):
                        tx = ty = None
                        target_heading = self._camera_heading
                        has_heading = False
                    if tx is not None:
                        if self._camera_x is None:
                            self._camera_x, self._camera_y = tx, ty
                            self._camera_heading = target_heading
                            self._camera_heading_valid = has_heading
                        else:
                            # 指数平滑与帧率无关；朝向走最短圆弧，避免 359°->1° 转一整圈
                            a = 1.0 - math.exp(-dt * 10.0)
                            self._camera_x += (tx - self._camera_x) * a
                            self._camera_y += (ty - self._camera_y) * a
                            self._camera_heading_valid = has_heading
                            if has_heading:
                                dh = (target_heading - self._camera_heading + 180.0) % 360.0 - 180.0
                                self._camera_heading += dh * a
                            else:
                                dh = 0.0
                            moving = (abs(tx - self._camera_x) > 0.015 or
                                      abs(ty - self._camera_y) > 0.015 or abs(dh) > 0.03)
                else:
                    # 没有有效位置时恢复全览，不保留上一次局部视角
                    self._camera_x = self._camera_y = None
                    self._camera_heading = 0.0
                    self._camera_heading_valid = False

                psig = None
                if player:
                    psig = (player.get('x'), player.get('y'), player.get('floor'),
                            player.get('heading'), player.get('time'))
                sig = (camera_key, scale, shape, position, psig,
                       locked, offset,
                       self._boss_signature(boss),
                       bool(ui.get('show_marker_names')),
                       tuple(sorted((ui.get('filters') or {}).items())),
                       tuple(ui.get('loot_containers') or []),
                       tuple(ui.get('loot_loose') or []))
                if sig != self._last_bitmap_sig or moving:
                    if now - self._last_render_at >= min_interval:
                        # 单帧渲染异常不能把整个渲染线程带崩：记下错误、按失败计，
                        # 连续失败才重建窗口，避免某张图数据问题让悬浮窗「永久消失」。
                        try:
                            ok = self._render_and_update(hwnd, ui, player, scale, shape,
                                                         position, boss, locked, offset)
                        except Exception:
                            import traceback
                            self.stats['last_error'] = traceback.format_exc(limit=3)
                            ok = False
                        if ok:
                            self._last_bitmap_sig = sig
                            self._last_render_at = now
                            self._fail_streak = 0
                        else:
                            self._fail_streak += 1
                            if self._fail_streak > 60:
                                break
                if moving:
                    time.sleep(min_interval)
                else:
                    time.sleep(0.05)
        except Exception:
            import traceback
            self.stats['last_error'] = traceback.format_exc(limit=3)
        finally:
            try:
                self._surface.free()
            except Exception:
                pass
            try:
                u32.DestroyWindow(hwnd)
            except Exception:
                pass

    @staticmethod
    def _boss_signature(boss):
        if not boss:
            return None
        items = boss.get('bosses') or []
        logging_state = boss.get('logging') or {}
        points = boss.get('boss_points') or []
        pmc = boss.get('pmc') or {}
        return (bool(boss.get('in_raid')), boss.get('map_id'),
                bool(boss.get('has_ai_data')), bool(logging_state.get('ai_trace')),
                bool(boss.get('raid_ended')), pmc.get('total'),
                tuple((b.get('role'), b.get('state'), b.get('alive'), b.get('dead'))
                      for b in items),
                tuple((round(p.get('x') or 0), round(p.get('y') or 0), p.get('floor'))
                      for p in points))

    # ---------- 地图数据 ----------
    def _load_map(self, map_id, floor):
        key = (map_id, floor)
        cached = self._map_cache.get(key)
        if cached is not None:
            self._map_cache.move_to_end(key)
            return cached
        import json
        cfg_path = os.path.join(self.data_dir, 'map_%s.json' % map_id)
        try:
            with open(cfg_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception:
            self._map_cache[key] = (None, None)
            return None, None
        cfg = data.get('config') or {}
        floors = cfg.get('floors') or []
        fl = None
        for f in floors:
            if str(f.get('key')) == str(floor):
                fl = f
                break
        if fl is None and floors:
            fl = floors[0]
        markers = cfg.get('markers') or []
        if fl is None:
            self._map_cache[key] = (None, None)
            return None, None
        png = os.path.join(self.assets_dir, 'maps_png', map_id, '%s.png' % fl.get('key'))
        img = None
        if os.path.exists(png):
            try:
                img = Image.open(png).convert('RGBA')
                img.load()
            except Exception:
                img = None
        entry = (img, (fl, markers))
        self._map_cache[key] = entry
        self._map_cache.move_to_end(key)
        while len(self._map_cache) > self.MAX_MAP_CACHE:
            self._map_cache.popitem(last=False)
        self.stats['map_cache'] = len(self._map_cache)
        return entry

    def _compose_base(self, map_id, floor, img, W, H, ox, oy, s, size):
        """把当前视口从源图裁出来再缩放到 size×size。

        旧做法是“整张图放大到 W*s → 再裁一块”，放大倍数一大就等于两次重采样，
        画面必然发虚。这里直接在源图坐标系里裁切，只做一次高质量缩放；
        源图本身就是矢量按 1:1（约 240 万~320 万像素）重新栅格化的，所以
        主地图放大到 8 倍时小地图仍然接近 1:1，不会糊。
        返回 (canvas, ox, oy)：ox/oy 是对齐到整数源像素后的绘制偏移，
        保证叠加的标记与底图严丝合缝。
        """
        sw, sh = img.size
        kx = sw / float(W) if W else 1.0     # 源像素 / 地图坐标
        ky = sh / float(H) if H else 1.0
        sx0 = -ox / s * kx
        sy0 = -oy / s * ky
        ix0, iy0 = int(math.floor(sx0)), int(math.floor(sy0))
        cx0, cy0 = max(0, ix0), max(0, iy0)
        cx1 = min(sw, int(math.ceil(sx0 + size * kx / s)))
        cy1 = min(sh, int(math.ceil(sy0 + size * ky / s)))

        key = (map_id, str(floor), cx0, cy0, cx1, cy1, size, round(s, 5))
        got = self._base_cache.get(key)
        if got is None:
            piece = None
            px = py = 0
            if cx1 > cx0 and cy1 > cy0:
                src_w, src_h = cx1 - cx0, cy1 - cy0
                tw = max(1, int(round(src_w * s / kx)))
                th = max(1, int(round(src_h * s / ky)))
                piece = img.crop((cx0, cy0, cx1, cy1))
                if tw >= src_w and th >= src_h:
                    # 放大：双三次 + 轻锐化，避免线性插值糊成一团
                    piece = piece.resize((tw, th), Image.BICUBIC)
                    if tw > src_w * 1.3:
                        piece = piece.filter(ImageFilter.UnsharpMask(
                            radius=1.1, percent=65, threshold=3))
                else:
                    piece = piece.resize((tw, th), Image.LANCZOS)
                px = int(round((cx0 - ix0) * s / kx))
                py = int(round((cy0 - iy0) * s / ky))
            got = (piece, px, py)
            self._base_cache[key] = got
            while len(self._base_cache) > self.MAX_BASE_CACHE:
                self._base_cache.popitem(last=False)
        piece, px, py = got
        canvas = Image.new('RGBA', (size, size), (0, 0, 0, 0))
        if piece is not None:
            canvas.paste(piece, (px, py))
        return canvas, -ix0 * s / kx, -iy0 * s / ky

    def _load_loot(self, map_id):
        if map_id in self._loot_cache:
            return self._loot_cache[map_id]
        import json
        try:
            with open(os.path.join(self.data_dir, 'loot_points.json'), 'r',
                      encoding='utf-8') as f:
                data = json.load(f)
            item = (data.get('maps') or {}).get(map_id)
        except Exception:
            item = None
        if len(self._loot_cache) > 4:
            self._loot_cache.clear()
        self._loot_cache[map_id] = item
        return item

    # ---------- 绘制 ----------
    def _get_font(self, size=10):
        size = max(9, int(size))
        if size in self._fonts:
            return self._fonts[size]
        for path in (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\simhei.ttf',
                     r'C:\Windows\Fonts\segoeui.ttf'):
            try:
                font = ImageFont.truetype(path, size)
                self._fonts[size] = font
                return font
            except Exception:
                pass
        font = ImageFont.load_default()
        self._fonts[size] = font
        return font

    @staticmethod
    def _category_color(category_path):
        root = str(category_path or '').split(' - ')[0].strip()
        palette = {
            '撤离点': (2, 229, 153),
            '出生点': (240, 228, 66),
            '任务相关': (245, 158, 11),
            '剧情相关': (167, 139, 250),
            '通行证文件': (56, 189, 248),
            '钥匙刷新点': (34, 211, 238),
            '可互动': (251, 113, 133),
        }
        return palette.get(root, (226, 232, 240))

    def _get_icon(self, url, dim=False, size=18):
        url = str(url or '')
        if url.startswith('/assets/'):
            rel = url[len('/assets/'):].replace('/', os.sep)
            path = os.path.normpath(os.path.join(self.assets_dir, rel))
        elif url.startswith('/uploads/mapIcon/'):
            # 分层小地图读原始地图数据，图标仍是网站路径；下载后的图标在 assets/icons
            path = os.path.normpath(os.path.join(
                self.assets_dir, 'icons', os.path.basename(url)))
        else:
            return None
        if not path.startswith(os.path.normpath(self.assets_dir)):
            return None
        size = max(10, int(size))
        key = (path, size, bool(dim))
        if key in self._icon_cache:
            return self._icon_cache[key]
        try:
            icon = Image.open(path).convert('RGBA')
            icon.thumbnail((size, size), Image.LANCZOS)
            if dim:
                alpha = icon.getchannel('A').point(lambda a: int(a * 0.25))
                icon.putalpha(alpha)
            self._icon_cache[key] = icon
            return icon
        except Exception:
            self._icon_cache[key] = None
            return None

    def _get_emoji(self, glyph, size):
        size = max(10, int(size))
        key = (glyph, size)
        if key in self._emoji_cache:
            return self._emoji_cache[key]
        try:
            font = ImageFont.truetype(r'C:\Windows\Fonts\seguiemj.ttf', size)
            im = Image.new('RGBA', (size * 2, size * 2), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((2, 2), glyph, font=font, embedded_color=True)
            bbox = im.getbbox()
            if bbox:
                im = im.crop(bbox)
                im.thumbnail((size, size), Image.LANCZOS)
            self._emoji_cache[key] = im
            return im
        except Exception:
            self._emoji_cache[key] = None
            return None

    @staticmethod
    def _paste_icon(canvas, icon, x, y):
        # paste 支持负坐标；alpha_composite 的 dest 不允许负值
        canvas.paste(icon, (int(round(x - icon.width / 2)),
                            int(round(y - icon.height / 2))), icon)

    @staticmethod
    def _area_points(raw):
        pts = []
        for p in raw or []:
            try:
                if isinstance(p, dict):
                    pts.append((float(p['x']), float(p['y'])))
                else:
                    pts.append((float(p[0]), float(p[1])))
            except (TypeError, ValueError, KeyError, IndexError):
                continue
        return pts

    def _draw_player_arrow(self, draw, px, py, heading, scale=1.0):
        # 凹尾箭头 + 白色外沿 + 深色中轴，静止小尺寸下也能一眼分辨箭头指向
        local = [(0, -12), (9, 10), (0, 5), (-9, 10)]
        local = [(x * scale, y * scale) for x, y in local]
        angle = math.radians(float(heading or 0.0))
        cs, sn = math.cos(angle), math.sin(angle)

        def rot(pt):
            x, y = pt
            return (px + x * cs - y * sn, py + x * sn + y * cs)

        pts = [rot(p) for p in local]
        draw.polygon(pts, fill=(2, 229, 153, 255))
        draw.line(pts + [pts[0]], fill=(0, 0, 0, 235),
                  width=max(4, int(round(5 * scale))), joint='curve')
        draw.line(pts + [pts[0]], fill=(255, 255, 255, 255),
                  width=max(2, int(round(2 * scale))), joint='curve')
        draw.line([rot((0, -7 * scale)), rot((0, 2 * scale))],
                  fill=(5, 83, 57, 255), width=max(2, int(round(2 * scale))))

    @staticmethod
    def _draw_player_dot(draw, px, py, scale=1.0):
        # 没有可靠朝向时退回绿色圆点，避免箭头乱指误导
        r = max(5, int(round(6 * scale)))
        draw.ellipse([px - r - 2, py - r - 2, px + r + 2, py + r + 2],
                     fill=(0, 0, 0, 210))
        draw.ellipse([px - r, py - r, px + r, py + r],
                     fill=(2, 229, 153, 255), outline=(255, 255, 255, 255),
                     width=max(2, int(round(2 * scale))))

    # ---------- 顶部首领状态行 ----------
    @staticmethod
    def _boss_chips(boss):
        """把首领状态压成一行小徽标。跟随者合并进首领，保持一行放得下。"""
        if not boss:
            return []
        items = boss.get('bosses') or []
        if not items:
            return []
        parent = {
            'followerBigPipe': 'bossKnight', 'followerBirdEye': 'bossKnight',
            'followerBully': 'bossBully', 'followerKojaniy': 'bossKojaniy',
            'followerSanitar': 'bossSanitar', 'followerZryachiy': 'bossZryachiy',
            'followerTagilla': 'bossTagilla',
        }
        merged = OrderedDict()
        for b in items:
            role = b.get('role') or ''
            state = b.get('state') or 'unknown'
            alive = b.get('alive') or 0
            dead = b.get('dead') or 0
            if role.startswith('follower'):
                tgt_role = parent.get(role)
                if tgt_role and tgt_role in merged:
                    tgt = merged[tgt_role]
                    tgt['alive'] += alive
                    tgt['dead'] += dead
                    if state == 'spawned' and tgt['state'] != 'spawned':
                        tgt['state'] = 'spawned'
                    continue
                continue
            if state == 'spawned' and alive == 0 and dead > 0:
                state = 'cleared'
            merged[role] = {
                'label': b.get('short') or b.get('name') or role,
                'state': state,
                'alive': alive,
                'dead': dead,
            }
        chips = list(merged.values())
        order = {'spawned': 0, 'cleared': 1, 'planned': 2, 'unknown': 3, 'not_planned': 4}
        chips.sort(key=lambda c: order.get(c['state'], 9))
        return chips

    @staticmethod
    def _bar_height(size, ui_ratio):
        pad = max(4, int(round(5 * ui_ratio)))
        row_h = max(15, int(round(18 * ui_ratio)))
        return pad * 2 + row_h

    def _draw_boss_row(self, canvas, boss, width, ui_ratio, top=0):
        in_raid = bool(boss and boss.get('in_raid'))
        has_ai = bool(boss and boss.get('has_ai_data'))
        trace_on = bool((boss or {}).get('logging', {}).get('ai_trace'))
        ended = bool(boss and boss.get('raid_ended')) and not in_raid
        # 没有 AI 详细日志时，日志里根本没有首领记录，不能拿「未知」冒充「未刷新」
        chips = self._boss_chips(boss) if has_ai else []
        ui_ratio = max(0.6, min(3.0, ui_ratio))
        font = self._get_font(max(9, int(round(10 * ui_ratio))))
        pad = max(3, int(round(4 * ui_ratio)))
        row_h = max(15, int(round(18 * ui_ratio)))
        dot_r = max(2, int(round(2.4 * ui_ratio)))

        entries = []
        if ended:
            entries.append({'text': '本局已结束', 'dot': None})
        elif not chips:
            if not boss or not boss.get('ok'):
                text = '首领监听未启动'
            elif not has_ai:
                # 日志里没有 AI 记录时，“需开启”比“等待战局”更可操作
                text = '等待战局记录' if trace_on else '需开启 AI 详细日志'
            elif not in_raid:
                text = '等待进入战局'
            else:
                text = '本图无可识别首领'
            entries.append({'text': text, 'dot': None})
        else:
            primary, other = [], []
            for c in chips:
                # 只保留「名字 + 剩余数量」，不再写“刷/计/无”，否则一行放不下
                if c['state'] in ('spawned', 'cleared'):
                    text = '%s %d' % (c['label'], c['alive'])
                else:
                    text = c['label']
                ent = {
                    'text': text,
                    'dot': BOSS_COLORS.get(c['state'], BOSS_COLORS['unknown']),
                    'state': c['state'],
                }
                (primary if c['state'] in ('spawned', 'cleared') else other).append(ent)
            pmc = boss.get('pmc') or {}
            pmc_ent = None
            if pmc.get('total') is not None:
                total = int(pmc.get('total') or 0)
                pmc_ent = {
                    'text': 'PMC %d' % total,
                    'dot': (BOSS_COLORS['pmc'] if total else BOSS_COLORS['unknown']),
                    'state': 'pmc' if total else 'not_planned',
                }
            # PMC 紧跟在已刷新的首领后面，避免被 "+N" 截掉
            entries = primary + ([pmc_ent] if pmc_ent else []) + other

        def measure(ent):
            try:
                w = font.getbbox(ent['text'])[2]
            except Exception:
                w = len(ent['text']) * 7
            return w + ((dot_r * 2 + 3) if ent['dot'] else 0)

        avail = width - pad * 2
        gap = max(3, int(round(6 * ui_ratio)))
        total = sum(measure(e) for e in entries) + gap * max(0, len(entries) - 1)
        hidden = 0
        while len(entries) > 1 and total > avail:
            entries.pop()
            hidden += 1
            total = sum(measure(e) for e in entries) + gap * max(0, len(entries) - 1)
        if hidden:
            entries[-1]['text'] += ' +%d' % hidden

        draw = ImageDraw.Draw(canvas, 'RGBA')
        # 半透明底条，保证在明亮地图上也看得清
        draw.rounded_rectangle([pad - 2, top + pad - 2, width - pad + 2,
                                top + pad + row_h + 1],
                               radius=max(4, int(round(6 * ui_ratio))),
                               fill=(8, 12, 18, 190))
        x = pad
        cy = top + pad + row_h / 2.0
        for ent in entries:
            w = measure(ent)
            if x + w > width - pad:
                break
            tx = x
            if ent['dot']:
                c = ent['dot']
                draw.ellipse([tx, cy - dot_r, tx + dot_r * 2, cy + dot_r],
                             fill=(c[0], c[1], c[2], 255),
                             outline=(0, 0, 0, 170))
                tx += dot_r * 2 + 3
            draw.text((tx, cy), ent['text'], font=font, anchor='lm',
                      fill=(238, 242, 247, 245))
            x += w + gap

    # ---------- 主渲染 ----------
    def _render_and_update(self, hwnd, ui, player, scale, shape, position, boss=None,
                           locked=True, offset=(0, 0)):
        render_start = time.perf_counter()
        map_id = ui.get('map_id')
        floor = ui.get('floor')
        if not map_id:
            return False
        img, meta = self._load_map(map_id, floor)
        if img is None or meta is None:
            return False
        fl, markers = meta
        actual_floor = str(fl.get('key'))
        W = float(fl.get('width') or 1600)
        H = float(fl.get('height') or 1600)
        zoom = float(ui.get('zoom') or 1.0)
        filters = ui.get('filters') or {}

        size = int(320 * max(0.5, min(3.0, scale)))
        ui_ratio = size / 320.0
        # 圆形小地图：状态行单独占顶部一条，地图缩小成圆放在它下面，
        # 避免徽标被圆形蒙版切掉。方形小地图则把状态行叠在地图顶部。
        win_size = size
        bar_h = self._bar_height(size, ui_ratio) if (self.show_boss_row and
                                                     shape == 'circle') else 0
        if bar_h:
            size = max(60, win_size - bar_h)
        fit = min(size / W, size / H)
        following = bool(player and str(player.get('floor')) == actual_floor and
                         self._camera_x is not None and self._camera_y is not None)
        if following:
            # 有位置：以玩家为屏幕中心。主地图缩放仍会影响小地图，但提供最低跟随倍率，
            # 避免“居中”后仍只是整张地图、看不出局部位置。
            s = fit * max(2.4, zoom)
            # 贴边时把镜头夹在图内，否则站在地图边缘会看到半个圆是空的
            half = size / (2.0 * s)
            cx = self._camera_x
            cy = self._camera_y
            cx = (W / 2.0 if W <= half * 2 else min(max(cx, half), W - half))
            cy = (H / 2.0 if H <= half * 2 else min(max(cy, half), H - half))
            ox = size / 2 - cx * s
            oy = size / 2 - cy * s
        else:
            # 没有位置：以全览为基准，但继续响应大地图放大
            s = fit * max(1.0, zoom)
            ox = (size - W * s) / 2
            oy = (size - H * s) / 2

        canvas, ox, oy = self._compose_base(map_id, actual_floor, img, W, H,
                                            ox, oy, s, size)
        draw = ImageDraw.Draw(canvas, 'RGBA')
        # 当前楼层标记很多时适当缩小图标，减少重叠；稀疏楼层保持清晰
        current_count = 0
        for m in markers:
            if (str(m.get('floor_key')) == actual_floor and
                    m.get('marker_type') != 'label' and
                    filters.get(m.get('category_id')) is True):
                current_count += 1
        marker_ratio = ui_ratio * (0.82 if current_count > 70 else 1.0)
        font = self._get_font(10 * ui_ratio)
        badge_r = max(8, int(round(12 * marker_ratio)))
        icon_size = max(14, int(round(19 * marker_ratio)))
        show_names = bool(ui.get('show_marker_names'))

        # 与主界面 renderMarkers() 同规则：区域和其他楼层标记保留并淡化，
        # 当前楼层最后绘制，确保它的小图标不会被其他楼层的色点盖住。
        ordered_markers = sorted(
            markers, key=lambda m: str(m.get('floor_key')) == actual_floor)
        for m in ordered_markers:
            marker_floor = str(m.get('floor_key'))
            # 狙击手一类“固定威胁”不跟楼层走：看哪一层都要画出来
            pin = is_no_floor_marker(m)
            other_floor = marker_floor != actual_floor and not pin
            kind = m.get('marker_type')
            if kind == 'label':
                if other_floor:
                    continue
                try:
                    mx = float(m.get('x')) * s + ox
                    my = float(m.get('y')) * s + oy
                except (TypeError, ValueError):
                    continue
                if -40 <= mx <= size + 40 and -20 <= my <= size + 20:
                    draw.text((mx, my), str(m.get('title') or ''), font=font, anchor='mm',
                              fill=(255, 255, 255, 235), stroke_width=2,
                              stroke_fill=(0, 0, 0, 220))
                continue
            # 与大地图 renderMarkers 一致：只在分类被显式打开时显示标记。
            # 用 is True（而非 is not False）是为了在筛选状态尚未同步过来时
            # 宁可暂时不显示，也不要像旧逻辑那样把全部标记都刷出来。
            if filters.get(m.get('category_id')) is not True:
                continue
            opacity = 0.25 if other_floor else 1.0
            if kind == 'area':
                pts = self._area_points(m.get('area_points'))
                if len(pts) >= 3:
                    screen = [(x * s + ox, y * s + oy) for x, y in pts]
                    draw.polygon(screen, fill=(245, 158, 11, int(38 * opacity)))
                    draw.line(screen + [screen[0]],
                              fill=(245, 158, 11, int(153 * opacity)), width=1)
            try:
                mx = float(m.get('x')) * s + ox
                my = float(m.get('y')) * s + oy
            except (TypeError, ValueError):
                continue
            edge = badge_r + 4
            if mx < -edge or my < -edge or mx > size + edge or my > size + edge:
                continue
            ring = self._category_color(m.get('category_path'))
            a = int(255 * opacity)
            if other_floor:
                # 其他楼层只保留缩小色点，避免大量大图标遮挡当前楼层
                rr = max(2, int(round(3 * ui_ratio)))
                draw.ellipse([mx - rr - 1, my - rr - 1, mx + rr + 1, my + rr + 1],
                             fill=(0, 0, 0, 100))
                draw.ellipse([mx - rr, my - rr, mx + rr, my + rr],
                             fill=(ring[0], ring[1], ring[2], 80))
                continue
            # 深色圆底 + 分类色环：既保留原始小图标，又能一眼区分类别
            draw.ellipse([mx - badge_r - 1, my - badge_r - 1,
                          mx + badge_r + 1, my + badge_r + 1],
                         fill=(0, 0, 0, 210))
            draw.ellipse([mx - badge_r, my - badge_r,
                          mx + badge_r, my + badge_r],
                         fill=(14, 19, 26, 225),
                         outline=(ring[0], ring[1], ring[2], a),
                         width=max(1, int(round(1.4 * ui_ratio))))
            if pin:
                # 狙击手：套一圈琥珀色虚线环（和主界面的 CSS 虚线环对应），
                # 一眼就能和普通标记区分开
                halo_r = badge_r + max(2, int(round(2.6 * ui_ratio)))
                lw = max(1, int(round(1.4 * ui_ratio)))
                for seg in range(8):
                    a0 = seg * 45 + 6
                    draw.arc([mx - halo_r, my - halo_r, mx + halo_r, my + halo_r],
                             a0, a0 + 26, fill=(245, 158, 11, 235), width=lw)
            icon = self._get_icon(m.get('icon'), dim=False, size=icon_size)
            if icon is not None:
                self._paste_icon(canvas, icon, mx, my)
            else:
                # 无图标资源时用分类色小菱形，不再统一画成圆点
                rr = max(3, int(round(badge_r * 0.62)))
                points = [(mx, my - rr), (mx + rr, my), (mx, my + rr), (mx - rr, my)]
                draw.polygon(points, fill=(ring[0], ring[1], ring[2], a),
                             outline=(0, 0, 0, int(230 * opacity)))
            if show_names and m.get('title'):
                draw.text((mx, my - badge_r - 3), str(m.get('title')), font=font,
                          anchor='ms', fill=(255, 255, 255, int(255 * opacity)),
                          stroke_width=max(2, int(round(2 * ui_ratio))),
                          stroke_fill=(0, 0, 0, int(220 * opacity)))

        # 用户选中的物资刷新点
        loot = self._load_loot(map_id)
        if loot:
            icon_px = max(10, int(round(12 * ui_ratio)))
            selected_c = set(ui.get('loot_containers') or [])
            selected_l = set(ui.get('loot_loose') or [])
            if selected_c:
                for p in (loot.get('containers') or []):
                    if str(p.get('floor')) != actual_floor or p.get('type') not in selected_c:
                        continue
                    try:
                        lx = float(p['x']) * s + ox
                        ly = float(p['y']) * s + oy
                    except (TypeError, ValueError, KeyError):
                        continue
                    if -10 <= lx <= size + 10 and -10 <= ly <= size + 10:
                        glyph = CONTAINER_GLYPHS.get(str(p.get('type')), '📦')
                        icon = self._get_emoji(glyph, icon_px)
                        if icon is not None:
                            self._paste_icon(canvas, icon, lx, ly)
            if selected_l:
                item_icons = {str(it.get('id')): it.get('icon') or ''
                              for it in (loot.get('looseItems') or [])}
                for p in (loot.get('loose') or []):
                    if str(p.get('floor')) != actual_floor:
                        continue
                    hits = [i for i in (p.get('items') or []) if i in selected_l]
                    if not hits:
                        continue
                    try:
                        lx = float(p['x']) * s + ox
                        ly = float(p['y']) * s + oy
                    except (TypeError, ValueError, KeyError):
                        continue
                    if -10 <= lx <= size + 10 and -10 <= ly <= size + 10:
                        icon = self._get_icon(item_icons.get(hits[0], ''), size=icon_px)
                        if icon is not None:
                            # 小暗底提升透明物品图标在复杂地形上的对比度
                            r = max(4, int(round(icon_px * 0.55)))
                            draw.ellipse([lx - r, ly - r, lx + r, ly + r],
                                         fill=(0, 0, 0, 95))
                            self._paste_icon(canvas, icon, lx, ly)

        # BOSS 刷新位置：红点（只画当前楼层、还在战局里活着的）
        for p in (boss or {}).get('boss_points') or []:
            if str(p.get('floor')) != actual_floor:
                continue
            try:
                bx = float(p['x']) * s + ox
                by = float(p['y']) * s + oy
            except (TypeError, ValueError, KeyError):
                continue
            if not (-12 <= bx <= size + 12 and -12 <= by <= size + 12):
                continue
            r = max(3, int(round(4.2 * ui_ratio)))
            halo = int(round(r * 2.3))
            c = BOSS_POINT_COLOR
            draw.ellipse([bx - halo, by - halo, bx + halo, by + halo],
                         fill=(c[0], c[1], c[2], 55))
            draw.ellipse([bx - r - 1, by - r - 1, bx + r + 1, by + r + 1],
                         fill=(0, 0, 0, 210))
            draw.ellipse([bx - r, by - r, bx + r, by + r],
                         fill=(c[0], c[1], c[2], 255),
                         outline=(255, 255, 255, 240),
                         width=max(1, int(round(1.4 * ui_ratio))))

        if player and str(player.get('floor')) == actual_floor:
            try:
                if following:
                    px, py = self._camera_x * s + ox, self._camera_y * s + oy
                    heading = self._camera_heading if self._camera_heading_valid else None
                else:
                    px = float(player.get('x')) * s + ox
                    py = float(player.get('y')) * s + oy
                    raw = player.get('heading')
                    heading = (float(raw) if raw is not None and
                               math.isfinite(float(raw)) else None)
                if heading is None:
                    self._draw_player_dot(draw, px, py, ui_ratio)
                else:
                    self._draw_player_arrow(draw, px, py, heading, ui_ratio)
            except (TypeError, ValueError):
                pass

        # 顶部一行首领刷新状态 + 形状蒙版
        frame = canvas
        if shape == 'circle':
            mask = Image.new('L', (size, size), 0)
            ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
            # 保留地图自身的透明像素，仅把圆形蒙版乘到原 alpha 上
            canvas.putalpha(ImageChops.multiply(canvas.getchannel('A'), mask))
            if bar_h:
                frame = Image.new('RGBA', (win_size, win_size), (0, 0, 0, 0))
                frame.paste(canvas, (0, bar_h))
        if self.show_boss_row:
            try:
                self._draw_boss_row(frame, boss, win_size, ui_ratio,
                                    top=0 if bar_h else 0)
            except Exception:
                pass
        if not locked:
            # 解锁态画一圈琥珀虚线：一眼就知道现在是「可拖动」模式，
            # 免得以为热键又没生效、反复按。
            try:
                self._draw_unlock_hint(frame, win_size, ui_ratio)
            except Exception:
                pass

        push_start = time.perf_counter()
        ok = self._push_bitmap(hwnd, frame, win_size, win_size, position, offset)
        now = time.perf_counter()
        if ok:
            self.stats['render_count'] += 1
        else:
            self.stats['errors'] += 1
        self.stats['last_push_ms'] = round((now - push_start) * 1000, 1)
        self.stats['last_render_ms'] = round((now - render_start) * 1000, 1)
        self.stats['last_render_at'] = time.time()
        return ok

    @staticmethod
    def _draw_unlock_hint(frame, size, ui_ratio):
        draw = ImageDraw.Draw(frame, 'RGBA')
        w = max(1, int(round(2 * ui_ratio)))
        inset = w
        color = (245, 158, 11, 225)
        dash, gap = max(6, int(round(9 * ui_ratio))), max(4, int(round(6 * ui_ratio)))
        lo, hi = inset, size - 1 - inset
        x = lo
        while x < hi:
            x2 = min(hi, x + dash)
            draw.line([(x, lo), (x2, lo)], fill=color, width=w)      # 上
            draw.line([(x, hi), (x2, hi)], fill=color, width=w)      # 下
            x += dash + gap
        y = lo
        while y < hi:
            y2 = min(hi, y + dash)
            draw.line([(lo, y), (lo, y2)], fill=color, width=w)      # 左
            draw.line([(hi, y), (hi, y2)], fill=color, width=w)      # 右
            y += dash + gap

    def _push_bitmap(self, hwnd, image, w, h, position, offset=(0, 0)):
        # 定位到屏幕四角 + 用户偏移（拖动/XY 微调都落在这里）
        sw = u32.GetSystemMetrics(0)
        sh = u32.GetSystemMetrics(1)
        pos = position if position in ('tl', 'tr', 'bl', 'br') else 'tr'
        base = {'tl': (0, 0), 'tr': (sw - w, 0),
                'bl': (0, sh - h), 'br': (sw - w, sh - h)}[pos]
        try:
            ox = int(offset[0])
            oy = int(offset[1])
        except (TypeError, IndexError, ValueError):
            ox = oy = 0
        x = base[0] + ox
        y = base[1] + oy
        # 至少留 48px 在屏幕里，拖飞了也能抓回来
        x = max(48 - w, min(sw - 48, x))
        y = max(0, min(sh - 48, y))
        self._anchor = base          # 拖动结束时用 base 反算偏移
        u32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, SWP_NOACTIVATE)

        surf = self._surface
        if not surf.ensure(w, h):
            return False
        # UpdateLayeredWindow 需要预乘 alpha 的 BGRA。全部分离/合并都由 Pillow
        # 在 C 层完成，避免逐像素 Python 循环造成每帧明显卡顿。
        r, g, b, a = image.convert('RGBa').split()
        bgra = Image.merge('RGBA', (b, g, r, a)).tobytes()
        ctypes.memmove(surf.bits, bgra, w * h * 4)
        g32.GdiFlush()

        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        pt_src = wt.POINT(0, 0)
        sz = wt.SIZE(w, h)
        pt_dst = wt.POINT(x, y)
        ok = u32.UpdateLayeredWindow(hwnd, surf.hdc_screen, ctypes.byref(pt_dst),
                                     ctypes.byref(sz), surf.hdc_mem,
                                     ctypes.byref(pt_src), 0,
                                     ctypes.byref(blend), ULW_ALPHA)
        if not ok:
            # 句柄失效时释放，下一帧重建（不会积累泄漏）
            surf.free()
            return False
        return True
