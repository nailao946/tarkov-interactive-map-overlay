# -*- coding: utf-8 -*-
"""
塔科夫本地地图定位工具 - 后端（桌面窗口版）
依赖：纯 Python 标准库 + Windows 自带 Edge（--app 窗口）；无第三方依赖。

功能：
  1. 服务前端 + 本地资源 + 地图数据
  2. 监听游戏截图目录，解析截图文件名坐标/四元数 → 定位
  3. 监听游戏日志目录，scene preset / RaidId 触发自动切换地图
  4. 按坐标(Y高度/区域)自动判定楼层
  5. 自定义截图按键（SendInput 模拟）→ 游戏内截图 → 读取坐标
  6. 可选：定位后删除单张 / 删除所有截图
  7. 自动探测游戏截图目录与日志目录
  8. 全局快捷键（RegisterHotKey）：开关悬浮地图 / 锁定 / 开关自动截图 / 缩放
  9. 独立置顶悬浮地图窗口（真透明、鼠标穿透、顶部一行首领刷新状态）
 10. 读取战局日志判断首领刷没刷（boss_monitor，可在弹窗与小地图查看）
 11. infoImg 弹图代理 + 磁盘缓存（超过上限自动清理）

启动：python app.py            （Edge 窗口模式）
      python app.py --web      （浏览器模式 http://127.0.0.1:8787）
"""
import json
import os
import re
import math
import sys
import threading
import time
import ctypes
import ctypes.wintypes as wt
import subprocess
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, 'frozen', False):
    # PyInstaller 打包：只读资源在 _MEIPASS，可写数据在 exe 同目录
    RESOURCE_ROOT = sys._MEIPASS
    APP_ROOT = os.path.dirname(sys.executable)
else:
    RESOURCE_ROOT = ROOT
    # 源码模式下 app.py 位于 Project/，配置与缓存仍放在上一层（与 exe 同级），
    # 这样源码运行和打包运行共用同一份 config.json / imgcache。
    APP_ROOT = (os.path.abspath(os.path.join(ROOT, '..'))
                if os.path.basename(ROOT).lower() == 'project' else ROOT)
DATA_DIR = os.path.join(RESOURCE_ROOT, 'data')
ASSETS_DIR = os.path.join(RESOURCE_ROOT, 'assets')
STATIC_DIR = os.path.join(RESOURCE_ROOT, 'static')
IMGCACHE_DIR = os.path.join(APP_ROOT, 'imgcache')
CONFIG_FILE = os.path.join(APP_ROOT, 'config.json')
# Edge 用户数据目录放在系统临时目录，避免在程序目录里堆出一堆缓存文件夹
EDGE_PROFILE_ROOT = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'),
                                 'TarkovMap', 'edge')

HOST = '127.0.0.1'
PORT = int(os.environ.get('TARKOV_PORT', '8787'))
BASE_URL = 'https://www.eftarkov.com'

os.makedirs(IMGCACHE_DIR, exist_ok=True)


def prune_imgcache(soft_limit_mb=200, hard_limit_mb=350):
    """图片缓存只增不减，用久了会占几百 MB。超过上限时按最久未用清掉一批。"""
    try:
        total = 0
        entries = []
        for root_dir, _dirs, files in os.walk(IMGCACHE_DIR):
            for name in files:
                p = os.path.join(root_dir, name)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                total += st.st_size
                entries.append((st.st_mtime, st.st_size, p))
        if total < hard_limit_mb * 1024 * 1024:
            return
        entries.sort()
        target = soft_limit_mb * 1024 * 1024
        for _mtime, size, p in entries:
            if total <= target:
                break
            try:
                os.remove(p)
                total -= size
            except OSError:
                pass
    except Exception:
        pass


# --------------------------------------------------------------------------
# 数据加载
# --------------------------------------------------------------------------
def load_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default if default is not None else {}


LOCATOR_CONFIGS = load_json(os.path.join(DATA_DIR, 'locator_configs.json'), {})
LOG_TARGETS = load_json(os.path.join(DATA_DIR, 'log_targets.json'), {})
LOG_LABELS = load_json(os.path.join(DATA_DIR, 'log_labels.json'), {})
MAPS_LIST = load_json(os.path.join(DATA_DIR, 'maps.json'), [])
BOSS_DATA = load_json(os.path.join(DATA_DIR, 'boss_data.json'), {})

# 钥匙索引（所有地图的钥匙/锁标记）
KEYS_INDEX = []


def build_keys_index():
    KEYS_INDEX.clear()
    for info in MAPS_LIST:
        data = load_json(os.path.join(DATA_DIR, 'map_%s.json' % info['id']), None)
        if not data or not data.get('config'):
            continue
        for mk in (data['config'].get('markers') or []):
            title = mk.get('title') or ''
            cat = mk.get('category') or ''
            if not title:
                continue
            if '钥匙' in title or '锁' in title or cat == '钥匙' or mk.get('key_item_id'):
                try:
                    x, y = float(mk.get('x', 0)), float(mk.get('y', 0))
                except (TypeError, ValueError):
                    continue
                KEYS_INDEX.append({
                    'id': mk.get('id'),
                    'title': title,
                    'map_id': info['id'],
                    'map_name': info['name'],
                    'floor': str(mk.get('floor_key')),
                    'x': x, 'y': y,
                    'item_id': mk.get('item_id') or mk.get('key_item_id') or '',
                })


build_keys_index()


# 小地图/大地图共用的“固定威胁”判定（狙击手一类的标记不分楼层显示）
_NO_FLOOR_KEYWORDS = ('狙击', 'sniper', 'marksman', '射手')


def _marker_no_floor(marker):
    if not marker:
        return False
    if marker.get('no_floor'):
        return True
    blob = '%s %s' % (marker.get('category_path') or '',
                      marker.get('category') or '')
    blob = blob.lower()
    return any(k in blob for k in _NO_FLOOR_KEYWORDS)


def default_filters_for_map(map_id):
    """与前端 defaultFilterState 一致的默认筛选。

    只打开「撤离点 - PMC / 转移点」和狙击手这类固定威胁，其余分类默认关闭。
    用途：日志自动切图（小地图不再短暂显示全部标记）时，后端能立即给出
    一份合理的默认筛选，而不必等主窗口（可能在后台被节流）把用户筛选推过来。
    """
    data = load_json(os.path.join(DATA_DIR, 'map_%s.json' % (map_id or '')), {})
    cfg = data.get('config') or {}
    categories = cfg.get('categories') or []
    cat_by_id = {}
    for c in categories:
        try:
            cat_by_id[str(c.get('id'))] = c
        except Exception:
            continue
    out = {str(c.get('id')): False for c in categories}

    def root_name(c):
        seen = set()
        cur = c
        while (cur and cur.get('parent_id') and
               str(cur.get('parent_id')) in cat_by_id and
               str(cur.get('id')) not in seen):
            seen.add(str(cur.get('id')))
            cur = cat_by_id[str(cur.get('parent_id'))]
        return str(cur.get('name') or '') if cur else ''

    for m in cfg.get('markers') or []:
        path = str(m.get('category_path') or '').strip()
        cat = cat_by_id.get(str(m.get('category_id')))
        by_path = path in ('撤离点 - PMC', '撤离点 - 转移点')
        by_tree = bool(cat and root_name(cat) == '撤离点' and
                       str(cat.get('name')) in ('PMC', '转移点'))
        if by_path or by_tree or _marker_no_floor(m):
            out[str(m.get('category_id'))] = True
    return out


def default_screenshot_dir():
    return os.path.join(os.path.expanduser('~'), 'Documents', 'Escape from Tarkov', 'Screenshots')


# --------------------------------------------------------------------------
# 目录自动探测
# --------------------------------------------------------------------------
def _is_valid_log_dir(d):
    if not d or not os.path.isdir(d):
        return False
    try:
        for name in os.listdir(d):
            if os.path.isdir(os.path.join(d, name)) and re.match(r'log_', name):
                return True
    except Exception:
        return False
    return False


def _extract_lnk_target(lnk_path):
    """从 .lnk 二进制里提取目标路径（启发式）。"""
    try:
        data = open(lnk_path, 'rb').read()
        m = re.search(rb'[A-Za-z]:\\[ -~]{3,}', data)
        if m:
            return m.group(0).decode('ascii', errors='ignore')
    except Exception:
        pass
    return None


def _scan_lnk_dirs():
    """扫描桌面与开始菜单的 .lnk，返回所有目标路径。"""
    targets = []
    user = os.path.expanduser('~')
    base_dirs = [
        os.path.join(user, 'Desktop'),
        os.path.join(user, 'AppData', 'Roaming', 'Microsoft', 'Windows', 'Start Menu', 'Programs'),
        r'C:\Users\Public\Desktop',
        r'C:\ProgramData\Microsoft\Windows\Start Menu\Programs',
    ]
    for base in base_dirs:
        try:
            for root, dirs, files in os.walk(base):
                for f in files:
                    if f.lower().endswith('.lnk'):
                        t = _extract_lnk_target(os.path.join(root, f))
                        if t:
                            targets.append(t)
        except Exception:
            pass
    return targets


def detect_log_dir():
    candidates = [
        r'C:\Battlestate Games\Escape From Tarkov\Logs',
        r'C:\Battlestate Games\EscapeFromTarkov\Logs',
        r'C:\Games\Escape From Tarkov\Logs',
        r'C:\Games\EscapeFromTarkov\Logs',
        r'C:\EFT\Logs',
        r'D:\Battlestate Games\Escape From Tarkov\Logs',
        r'D:\Games\Escape From Tarkov\Logs',
        r'D:\Battlestate Games\EscapeFromTarkov\Logs',
        r'D:\Games\EscapeFromTarkov\Logs',
    ]
    # 注册表
    try:
        import winreg
        reg_keys = [
            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Battlestate Games\EscapeFromTarkov'),
            (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Battlestate Games\EscapeFromTarkov'),
            (winreg.HKEY_CURRENT_USER, r'SOFTWARE\Battlestate Games\EscapeFromTarkov'),
        ]
        for root, key in reg_keys:
            try:
                with winreg.OpenKey(root, key) as k:
                    for value_name in ('InstallPath', 'Path', 'InstallLocation'):
                        try:
                            v, _ = winreg.QueryValueEx(k, value_name)
                            if v:
                                candidates.insert(0, os.path.join(v, 'Logs'))
                        except Exception:
                            pass
            except Exception:
                pass
    except Exception:
        pass
    # 快捷方式 .lnk 目标路径
    for t in _scan_lnk_dirs():
        if 'tarkov' in t.lower() or 'battlestate' in t.lower():
            # t 是 exe 路径，取其所在目录的 Logs
            exe_dir = os.path.dirname(t)
            if _is_valid_log_dir(os.path.join(exe_dir, 'Logs')):
                candidates.append(os.path.join(exe_dir, 'Logs'))
            elif _is_valid_log_dir(os.path.join(os.path.dirname(exe_dir), 'Logs')):
                candidates.append(os.path.join(os.path.dirname(exe_dir), 'Logs'))
    # 扫描盘符根目录
    for drive in ('C:\\', 'D:\\'):
        try:
            for name in os.listdir(drive):
                if 'tarkov' in name.lower() or 'battlestate' in name.lower():
                    root_dir = os.path.join(drive, name)
                    if os.path.isdir(root_dir):
                        if _is_valid_log_dir(os.path.join(root_dir, 'Logs')):
                            candidates.append(os.path.join(root_dir, 'Logs'))
                        try:
                            for sub in os.listdir(root_dir):
                                s = os.path.join(root_dir, sub)
                                if os.path.isdir(s) and _is_valid_log_dir(os.path.join(s, 'Logs')):
                                    candidates.append(os.path.join(s, 'Logs'))
                        except Exception:
                            pass
        except Exception:
            pass
    for c in candidates:
        if _is_valid_log_dir(c):
            return c
    return ''


def detect_screenshot_dir():
    p = default_screenshot_dir()
    if os.path.isdir(p):
        return p
    log_dir = detect_log_dir()
    if log_dir:
        alt = os.path.join(os.path.dirname(log_dir), 'Screenshots')
        if os.path.isdir(alt):
            return alt
    return p


def detect_dirs():
    return {'screenshot_dir': detect_screenshot_dir(), 'log_dir': detect_log_dir()}


# --------------------------------------------------------------------------
# 按键映射 + SendInput
# --------------------------------------------------------------------------
KEY_MAP = {
    'printscreen': 0x2C, 'prtsc': 0x2C, 'prtscr': 0x2C, 'print_screen': 0x2C,
    'prtscn': 0x2C, 'sysrq': 0x2C,
    'space': 0x20, '空格': 0x20, 'spacebar': 0x20,
    'enter': 0x0D, '回车': 0x0D, 'return': 0x0D,
    'esc': 0x1B, 'escape': 0x1B,
    'tab': 0x09,
    'backspace': 0x08, '退格': 0x08,
    'delete': 0x2E, 'del': 0x2E,
    'home': 0x24, 'end': 0x23,
    'pageup': 0x21, 'pagedown': 0x22, 'pgup': 0x21, 'pgdn': 0x22,
    'left': 0x25, 'right': 0x27, 'up': 0x26, 'down': 0x28,
    'insert': 0x2D, 'ins': 0x2D,
    'scrolllock': 0x91,
    '+': 0xBB, '=': 0xBB, 'plus': 0xBB, 'add': 0xBB,
    '-': 0x0BD, '_': 0x0BD, 'minus': 0x0BD, 'subtract': 0x0BD,
    ',': 0xBC, '.': 0xBE, '/': 0xBF, ';': 0xBA, "'": 0xDE, '[': 0xDB, ']': 0xDD,
    '\\': 0xDC, '`': 0xC0,
}
for i in range(1, 13):
    KEY_MAP['f%d' % i] = 0x70 + i - 1
for i in range(10):
    KEY_MAP[str(i)] = 0x30 + i
    KEY_MAP['num%d' % i] = 0x60 + i
for c in 'abcdefghijklmnopqrstuvwxyz':
    KEY_MAP[c] = 0x41 + (ord(c) - ord('a'))


def parse_key(name):
    key = str(name or '').strip().lower().replace('-', '').replace(' ', '')
    if key in KEY_MAP:
        return KEY_MAP[key]
    if len(key) == 1:
        o = ord(key)
        if 0x30 <= o <= 0x39:
            return o
        if 0x61 <= o <= 0x7A:
            return o - 0x20
        if 0x41 <= o <= 0x5A:
            return o
    return None


ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [('dx', ctypes.c_long), ('dy', ctypes.c_long),
                ('mouseData', ctypes.c_ulong), ('dwFlags', ctypes.c_ulong),
                ('time', ctypes.c_ulong), ('dwExtraInfo', ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [('wVk', ctypes.c_ushort), ('wScan', ctypes.c_ushort),
                ('dwFlags', ctypes.c_ulong), ('time', ctypes.c_ulong),
                ('dwExtraInfo', ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [('uMsg', ctypes.c_ulong), ('wParamL', ctypes.c_ushort),
                ('wParamH', ctypes.c_ushort)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [('mi', _MOUSEINPUT), ('ki', _KEYBDINPUT), ('hi', _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [('type', ctypes.c_ulong), ('union', _INPUTUNION)]


KEYEVENTF_KEYUP = 0x0002


def send_key(name):
    vk = parse_key(name)
    if vk is None:
        return False
    try:
        user32 = ctypes.windll.user32
        inp = _INPUT()
        inp.type = 1
        inp.union.ki.wVk = vk
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        inp.union.ki.dwFlags = KEYEVENTF_KEYUP
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# 全局热键（RegisterHotKey）
# --------------------------------------------------------------------------
MOD_ALT = 0x1
MOD_CONTROL = 0x2
MOD_SHIFT = 0x4
MOD_WIN = 0x8
WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001

_MOD_NAMES = {'ctrl': MOD_CONTROL, 'control': MOD_CONTROL, 'alt': MOD_ALT,
              'shift': MOD_SHIFT, 'win': MOD_WIN, 'windows': MOD_WIN}


def parse_hotkey(s):
    """'Ctrl+Shift+F9' -> (modifiers, vk) 或 (None, None)。"""
    if not s:
        return None, None
    mods = 0
    vk = None
    for part in str(s).strip().split('+'):
        p = part.strip().lower()
        if not p:
            continue
        if p in _MOD_NAMES:
            mods |= _MOD_NAMES[p]
        else:
            vk = parse_key(p)
    return (mods, vk) if vk is not None else (None, None)


# RegisterHotKey(NULL, ...) 会把 WM_HOTKEY 投递到「调用注册的那个线程」的队列。
# 因此注册与消息泵必须在同一个线程里做，否则热键注册成功却永远没人收得到消息。
_USER32_LE = ctypes.WinDLL('user32', use_last_error=True)


class HotkeyListener(threading.Thread):
    """注册并监听全局热键（注册与消息泵同线程，支持运行时改键）。"""

    def __init__(self):
        super().__init__(daemon=True)
        self.callbacks = {}          # id -> callback
        self._specs = {}             # id -> (hotkey_str, callback)，主线程写
        self._registered = set()
        self._status = {}            # id -> 诊断信息
        self._spec_lock = threading.Lock()
        self._dirty = threading.Event()
        self._dirty.set()

    def register(self, hid, hotkey_str, callback):
        """只排队，真正的 RegisterHotKey 由监听线程执行。"""
        with self._spec_lock:
            self._specs[hid] = (hotkey_str, callback)
        self._dirty.set()
        return True

    def rebuild(self):
        """设置页改了快捷键后调用：在监听线程里全部反注册再重新注册。"""
        self._dirty.set()

    def status(self):
        with self._spec_lock:
            return dict(self._status)

    def _apply(self):
        u = ctypes.windll.user32
        for hid in list(self._registered):
            try:
                _USER32_LE.UnregisterHotKey(None, hid)
            except Exception:
                pass
        self._registered.clear()
        with self._spec_lock:
            specs = dict(self._specs)
        callbacks, status = {}, {}
        for hid, (hs, cb) in sorted(specs.items()):
            mods, vk = parse_hotkey(hs)
            if vk is None:
                status[hid] = {'hotkey': hs, 'ok': False, 'error': '按键无法解析'}
                continue
            try:
                ctypes.set_last_error(0)
                ok = bool(_USER32_LE.RegisterHotKey(None, hid, mods, vk))
                err = ctypes.get_last_error()
            except Exception as exc:
                ok, err = False, str(exc)
            if ok:
                self._registered.add(hid)
                callbacks[hid] = cb
                status[hid] = {'hotkey': hs, 'ok': True, 'mods': mods, 'vk': vk}
            else:
                hint = '（已被其它程序占用）' if err == 1409 else ''
                status[hid] = {'hotkey': hs, 'ok': False, 'mods': mods, 'vk': vk,
                               'error': '注册失败 err=%s%s' % (err, hint)}
        self.callbacks = callbacks
        self._status = status

    def run(self):
        self._apply()
        u = ctypes.windll.user32
        msg = wt.MSG()
        while True:
            try:
                if self._dirty.is_set():
                    self._dirty.clear()
                    self._apply()
                # 非阻塞泵消息；WM_HOTKEY 就落在本线程队列里
                while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                    if msg.message == WM_HOTKEY:
                        cb = self.callbacks.get(msg.wParam)
                        if cb:
                            try:
                                cb()
                            except Exception:
                                pass
                time.sleep(0.02)
            except Exception:
                time.sleep(0.05)


# --------------------------------------------------------------------------
# 坐标解析（与 eftarkov.com 完全一致的算法）
# --------------------------------------------------------------------------
SCREENSHOT_RE = re.compile(
    r'_\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)'
    r'_\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)'
    r'\s*,\s*(-?\d+(?:\.\d+)?)(?:_|\s|$)'
)


def parse_screenshot_name(name):
    text = os.path.basename(str(name or '')).strip()
    m = SCREENSHOT_RE.search(text)
    if not m:
        return None
    try:
        x, y, z = float(m.group(1)), float(m.group(2)), float(m.group(3))
        qx, qy, qz, qw = (float(m.group(4)), float(m.group(5)),
                          float(m.group(6)), float(m.group(7)))
    except ValueError:
        return None
    heading = math.degrees(math.atan2(2 * (qw * qy + qx * qz), 1 - 2 * (qy * qy + qz * qz)))
    return {'x': x, 'y': y, 'z': z, 'heading': heading,
            'quat': (qx, qy, qz, qw)}


def map_heading_from_quat(cal, quat):
    """把玩家四元数朝向投影到该地图的像素坐标系。

    不能只取世界 Y 轴偏航角再加固定偏移：每张地图的 xFromX/xFromZ/yFromX/yFromZ
    可能包含旋转、缩放甚至镜像。正确做法是把四元数前向量先转到世界 XZ，再用
    同一组线性系数映射到地图 XY，最后换算成屏幕顺时针角度（0=向上）。
    """
    if not cal or not quat:
        return None
    try:
        qx, qy, qz, qw = (float(v) for v in quat)
    except (TypeError, ValueError):
        return None
    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if not math.isfinite(norm) or norm < 1e-6:
        return None
    qx, qy, qz, qw = qx / norm, qy / norm, qz / norm, qw / norm
    # Unity 左手坐标系中 (0,0,1) 经四元数旋转后的水平前向量。
    fx = 2.0 * (qx * qz + qw * qy)
    fz = 1.0 - 2.0 * (qx * qx + qy * qy)
    horiz = math.hypot(fx, fz)
    if horiz < 1e-5:
        return None  # 几乎垂直看天/看地，水平朝向无意义
    fx, fz = fx / horiz, fz / horiz
    ax, az, bx, bz = locator_linear_coefficients(cal)
    dx = ax * fx + az * fz
    dy = bx * fx + bz * fz
    if math.hypot(dx, dy) < 1e-9:
        return None
    # 地图像素 y 向下；本地箭头 0° 指向屏幕上方。
    return (math.degrees(math.atan2(dx, -dy)) + 360.0) % 360.0


def locator_linear_coefficients(cal):
    def num(v, default=0.0):
        try:
            return float(v) if v is not None and math.isfinite(float(v)) else default
        except (TypeError, ValueError):
            return default
    ax = num(cal.get('xFromX')) if cal.get('xFromX') is not None else num(cal.get('scaleX'))
    az = num(cal.get('xFromZ'))
    bx = num(cal.get('yFromX'))
    bz = num(cal.get('yFromZ')) if cal.get('yFromZ') is not None else num(cal.get('scaleZ'))
    return ax, az, bx, bz


def locator_correction(cal, gx, gz):
    points = cal.get('correctionPoints') or []
    if not points:
        return 0.0, 0.0
    power = max(1, int(cal.get('correctionPower') or 2))
    radius_raw = cal.get('correctionRadius')
    radius = float(radius_raw) if radius_raw is not None and math.isfinite(float(radius_raw)) and float(radius_raw) > 0 else float('inf')
    total_w = 0.0
    sum_x = 0.0
    sum_y = 0.0
    for p in points:
        try:
            px, pz = float(p['x']), float(p['z'])
            dx, dy = float(p.get('dx') or 0), float(p.get('dy') or 0)
        except (TypeError, ValueError, KeyError):
            continue
        dist = math.hypot(gx - px, gz - pz)
        if dist < 0.05:
            return dx, dy
        if dist > radius:
            continue
        w = 1.0 / math.pow(max(dist, 0.05), power)
        total_w += w
        sum_x += dx * w
        sum_y += dy * w
    if total_w <= 0:
        return 0.0, 0.0
    return sum_x / total_w, sum_y / total_w


def world_point_to_map(cal, game_x, game_z):
    if not cal:
        return None
    try:
        gx, gz = float(game_x), float(game_z)
    except (TypeError, ValueError):
        return None
    ax, az, bx, bz = locator_linear_coefficients(cal)
    cx, cy = locator_correction(cal, gx, gz)
    origin_x = float(cal.get('originX') or 0)
    origin_y = float(cal.get('originY') or 0)
    return {'x': origin_x + gx * ax + gz * az + cx, 'y': origin_y + gx * bx + gz * bz + cy}


def project_game_point(map_id, game_x, game_y, game_z):
    """游戏世界坐标 → 地图像素坐标 + 楼层（供 BOSS 打点用）。"""
    cal = LOCATOR_CONFIGS.get(map_id or '')
    if not cal:
        return None
    pt = world_point_to_map(cal, game_x, game_z)
    if not pt:
        return None
    try:
        gy = float(game_y)
    except (TypeError, ValueError):
        return None
    return {
        'x': round(pt['x'], 1),
        'y': round(pt['y'], 1),
        'floor': floor_from_height(cal, gy, float(game_x), float(game_z), map_id),
    }


def _num_or_none(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f):
        return None
    return f


def _zone_contains_xz(zone, gx, gz):
    """判断玩家 XZ 是否落在楼层区域内（多边形优先，其次矩形）。"""
    pts = zone.get('points')
    if isinstance(pts, list) and len(pts) >= 3:
        try:
            inside = False
            on_boundary = False
            eps = max(0.01, float(zone.get('boundaryEpsilon') or 0.35))
            for i in range(len(pts)):
                xi, zi = float(pts[i][0]), float(pts[i][1])
                xj, zj = float(pts[(i + 1) % len(pts)][0]), float(pts[(i + 1) % len(pts)][1])
                vx, vz = xi - xj, zi - zj
                wx, wz = gx - xj, gz - zj
                len2 = vx * vx + vz * vz
                t = (wx * vx + wz * vz) / len2 if len2 > 0 else 0.0
                t = max(0.0, min(1.0, t))
                px, pz = xj + t * vx, zj + t * vz
                if math.hypot(gx - px, gz - pz) <= eps:
                    on_boundary = True
                    break
                if ((zi > gz) != (zj > gz)) and (gx < (xj - xi) * (gz - zi) / ((zj - zi) or 1e-9) + xi):
                    inside = not inside
            return on_boundary or inside
        except (TypeError, ValueError, IndexError):
            return False
    min_x = _num_or_none(zone.get('minX'))
    max_x = _num_or_none(zone.get('maxX'))
    min_z = _num_or_none(zone.get('minZ'))
    max_z = _num_or_none(zone.get('maxZ'))
    in_x = (min_x is None or gx >= min_x) and (max_x is None or gx <= max_x)
    in_z = (min_z is None or gz >= min_z) and (max_z is None or gz <= max_z)
    return in_x and in_z


def _zone_height_distance(zone, gy, gx, gz):
    """玩家高度到该楼层区域的高度差；返回 None 表示该区域没有高度约束。"""
    py = zone.get('planeY')
    if isinstance(py, dict):
        px = _num_or_none(py.get('x'))
        pz = _num_or_none(py.get('z'))
        pc = _num_or_none(py.get('c'))
        if px is not None and pz is not None and pc is not None:
            return abs(gy - (px * gx + pz * gz + pc))
    lo = _num_or_none(zone.get('minY'))
    hi = _num_or_none(zone.get('maxY'))
    if lo is None and hi is None:
        return None
    if lo is None:
        lo = float('-inf')
    if hi is None:
        hi = float('inf')
    if lo <= gy <= hi:
        return 0.0
    return lo - gy if gy < lo else gy - hi


def _zone_matches(zone, gx, gz, gy):
    if not _zone_contains_xz(zone, gx, gz):
        return False
    dist = _zone_height_distance(zone, gy, gx, gz)
    if dist is None:
        return True
    py = zone.get('planeY')
    if isinstance(py, dict):
        # 斜面区域（楼梯）用平面高度 + 容差判定，而不是写死 minY/maxY。
        tol = max(0.0, float(py.get('tolerance') or 1))
        return dist <= tol
    return dist == 0.0


def _nearest_zone_floor(zones, gx, gz, gy, tolerance):
    """高度刚刚越界时的兜底：同一栋楼内按高度就近归层。

    只对同时写了 minY/maxY 的“楼板区域”生效：
    玩家站在 2 楼楼梯口/夹层，或区域把高度写死成 25.5、实际高度 24.8 时，
    精确匹配会掉回 1 楼，这里按高度差归到最近楼层。
    开区间区域（只写 minY 或 maxY）不参与，避免把整栋楼都算成高层。
    """
    best = None
    best_dist = None
    for zone in zones:
        if _num_or_none(zone.get('minY')) is None or _num_or_none(zone.get('maxY')) is None:
            continue
        if not _zone_contains_xz(zone, gx, gz):
            continue
        dist = _zone_height_distance(zone, gy, gx, gz)
        if dist is None or dist > tolerance:
            continue
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best = zone
    if best is not None:
        return str(best.get('floor'))
    return None


def floor_from_height(cal, game_y, game_x=None, game_z=None, map_id=None):
    """返回楼层 key；map_id 给了才会用「手动标定」数据。"""
    return _floor_detect(cal, game_y, game_x, game_z, map_id)[0]


def _floor_detect(cal, game_y, game_x=None, game_z=None, map_id=None):
    """楼层识别，返回 (楼层 key, 依据)。

    依据取值：calib（玩家标定）/ priority-zone / sample / zone / zone-near /
    band / fallback。界面会把它显示出来，方便看出为什么判成了这一层。

    标定数据（data/floor_calib.json）解决的是“区域/高度表本身不准”的地图：
    玩家点一次“记为当前层”，就以那个点为锚，按层高换算整栋楼的楼层。
    """
    if map_id:
        hit = _calib_lookup(map_id, cal, game_y, game_x, game_z)
        if hit:
            return hit

    if game_x is not None and game_z is not None:
        gx, gz, gy = float(game_x), float(game_z), float(game_y)
        priority = cal.get('floorPriorityZones') or []
        zones = cal.get('floorZones') or []

        for zone in priority:
            if _zone_matches(zone, gx, gz, gy):
                return str(zone['floor']), 'priority-zone'

        samples = cal.get('floorSamples') or []
        sample_radius = _num_or_none(cal.get('floorSampleRadius')) or 0
        sample_y_radius = _num_or_none(cal.get('floorSampleYRadius'))
        if sample_y_radius is None:
            sample_y_radius = float('inf')
        if samples and sample_radius > 0:
            best = None
            best_score = float('inf')
            for s in samples:
                try:
                    dx = gx - float(s['x'])
                    dz = gz - float(s['z'])
                    dy = abs(gy - float(s['y']))
                except (TypeError, ValueError, KeyError):
                    continue
                h = math.hypot(dx, dz)
                if h > sample_radius or dy > sample_y_radius:
                    continue
                score = h + dy * 5
                if score < best_score:
                    best_score = score
                    best = s
            if best:
                return str(best['floor']), 'sample'

        for zone in zones:
            if _zone_matches(zone, gx, gz, gy):
                return str(zone['floor']), 'zone'

        # 精确匹配全部失败后，允许高度有小幅越界（楼梯、夹层、采样误差）。
        # 只对 XZ 命中同一区域的点生效，不会把楼外地面误判成楼上。
        tolerance = _num_or_none(cal.get('floorYTolerance'))
        if tolerance is None:
            tolerance = 2.0
        floor = _nearest_zone_floor(priority, gx, gz, gy, tolerance)
        if floor:
            return floor, 'zone-near'
        floor = _nearest_zone_floor(zones, gx, gz, gy, tolerance)
        if floor:
            return floor, 'zone-near'

    bands = cal.get('floorBands') or []
    if bands:
        # 这张图被标定过 → 高度表整体平移，修正“明明在二楼却判成一楼”
        offset = _calib_offset(map_id)
        y = float(game_y) - offset
        for band in bands:
            max_y = _num_or_none(band.get('maxY'))
            if max_y is None:
                max_y = float('inf')
            if y <= max_y:
                return str(band['floor']), 'band'
    return str(cal.get('fallbackFloor') or cal.get('floor') or '1'), 'fallback'


# --------------------------------------------------------------------------
# 楼层标定：玩家手动修正后按层高换算，整栋楼/整张图都能跟着修正
# --------------------------------------------------------------------------
# 标定数据必须写在 exe 同目录（打包后 data/ 在 _MEIPASS 临时解包区，重启就没了）
FLOOR_CALIB_FILE = os.path.join(APP_ROOT, 'floor_calib.json')
FLOOR_CALIB_RADIUS = 40.0     # 标定点附近多少米内认为“同一栋楼”
DEFAULT_STOREY = 3.2          # 默认层高（米）


def load_floor_calib():
    data = load_json(FLOOR_CALIB_FILE, {})
    if not isinstance(data, dict):
        return {}
    out = {}
    for mid, item in data.items():
        if not isinstance(item, dict):
            continue
        samples = []
        for s in (item.get('samples') or []):
            try:
                samples.append({'x': float(s['x']), 'z': float(s['z']),
                                'y': float(s['y']), 'floor': str(s['floor'])})
            except (TypeError, ValueError, KeyError):
                continue
        entry = {'samples': samples}
        if item.get('offset') is not None:
            try:
                entry['offset'] = float(item['offset'])
            except (TypeError, ValueError):
                pass
        out[mid] = entry
    return out


FLOOR_CALIB = load_floor_calib()


def save_floor_calib():
    payload = {}
    for mid, item in FLOOR_CALIB.items():
        entry = {'samples': item.get('samples') or []}
        if item.get('offset') is not None:
            entry['offset'] = round(float(item['offset']), 3)
        if entry['samples'] or 'offset' in entry:
            payload[mid] = entry
    try:
        tmp = FLOOR_CALIB_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        os.replace(tmp, FLOOR_CALIB_FILE)
    except Exception:
        pass


def _calib_entry(map_id):
    return FLOOR_CALIB.get(map_id or '') or {}


def _calib_offset(map_id):
    entry = _calib_entry(map_id)
    offset = entry.get('offset')
    return float(offset) if offset is not None else 0.0


def _floor_keys(map_id):
    """地图的楼层 key 列表（只缓存这一小段，不缓存整份地图数据）。"""
    key = map_id or ''
    if key in MAP_DATA_CACHE:
        return MAP_DATA_CACHE[key]
    data = load_json(os.path.join(DATA_DIR, 'map_%s.json' % key), {})
    cfg = (data or {}).get('config') or {}
    keys = [str(f.get('key')) for f in (cfg.get('floors') or [])]
    if len(MAP_DATA_CACHE) > 24:
        MAP_DATA_CACHE.clear()
    MAP_DATA_CACHE[key] = keys
    return keys


def _calib_lookup(map_id, cal, game_y, game_x, game_z):
    """用玩家标定点 + 层高换算楼层。"""
    entry = _calib_entry(map_id)
    samples = entry.get('samples') or []
    if not samples or game_x is None or game_z is None:
        return None
    try:
        gx, gz, gy = float(game_x), float(game_z), float(game_y)
    except (TypeError, ValueError):
        return None
    best = None
    best_d = None
    for s in samples:
        h = math.hypot(gx - s['x'], gz - s['z'])
        if h > FLOOR_CALIB_RADIUS:
            continue
        if best_d is None or h < best_d:
            best_d = h
            best = s
    if best is None:
        return None
    keys = _floor_keys(map_id)
    if not keys:
        return None
    storey = _num_or_none(cal.get('floorStorey')) or DEFAULT_STOREY
    try:
        base = keys.index(str(best['floor']))
    except ValueError:
        return None
    levels = int(round((gy - best['y']) / storey))
    idx = max(0, min(len(keys) - 1, base + levels))
    return keys[idx], 'calib'


def add_floor_sample(map_id, floor, game_x, game_y, game_z):
    """记录一个“这个位置是这层”的标定点，并重算高度表偏移。"""
    keys = _floor_keys(map_id)
    if not keys:
        return {'ok': False, 'error': '未知地图'}
    floor = str(floor)
    if floor not in keys:
        return {'ok': False, 'error': '该地图没有这一层'}
    try:
        gx, gy, gz = float(game_x), float(game_y), float(game_z)
    except (TypeError, ValueError):
        return {'ok': False, 'error': '坐标无效'}
    entry = FLOOR_CALIB.setdefault(map_id, {'samples': []})
    samples = entry.setdefault('samples', [])
    # 同一位置重复标定 → 覆盖
    samples[:] = [s for s in samples
                  if math.hypot(gx - s['x'], gz - s['z']) > 1.5]
    samples.append({'x': round(gx, 2), 'z': round(gz, 2),
                    'y': round(gy, 2), 'floor': floor})
    if len(samples) > 200:
        del samples[:-200]
    cal = LOCATOR_CONFIGS.get(map_id) or {}
    entry['offset'] = _compute_band_offset(map_id, cal, samples)
    save_floor_calib()
    return {'ok': True, 'floor': floor, 'samples': len(samples),
            'offset': entry.get('offset'), 'bands': _shift_bands(cal, entry)}


def _compute_band_offset(map_id, cal, samples):
    """用标定点反推高度表整体的偏差。

    floorBands 是“高度 → 楼层”的绝对阈值；有些图（例如街区/中心区）这份阈值
    整体偏了半层到一层，导致人在二楼却判成一楼。这里取标定点与它所在楼层
    高度区间中值之差的中位数，作为整张图的修正量。
    """
    bands = cal.get('floorBands') or []
    if not bands or not samples:
        return None
    storey = _num_or_none(cal.get('floorStorey')) or DEFAULT_STOREY
    diffs = []
    lower = float('-inf')
    spans = []
    for b in bands:
        hi = _num_or_none(b.get('maxY'))
        spans.append((str(b.get('floor')), lower, hi))
        lower = hi if hi is not None else float('inf')
    for s in samples:
        for key, lo, hi in spans:
            if key != str(s['floor']):
                continue
            if hi is None:
                center = (lo if lo != float('-inf') else 0.0) + storey * 0.5
            elif lo == float('-inf'):
                center = hi - storey * 0.5
            else:
                center = (lo + hi) / 2.0
            diffs.append(float(s['y']) - center)
            break
    if not diffs:
        return None
    diffs.sort()
    return round(diffs[len(diffs) // 2], 3)


def _shift_bands(cal, entry):
    """返回修正后的高度表，仅用于界面展示。"""
    bands = cal.get('floorBands') or []
    offset = entry.get('offset') if entry else None
    if not bands or offset is None:
        return None
    out = []
    for b in bands:
        mx = b.get('maxY')
        out.append({'floor': str(b.get('floor')),
                    'maxY': None if mx is None else round(float(mx) + float(offset), 2)})
    return out


MAP_DATA_CACHE = {}


def floor_calib_summary(map_id):
    entry = _calib_entry(map_id)
    return {'samples': len(entry.get('samples') or []),
            'offset': entry.get('offset'),
            'bands': _shift_bands(LOCATOR_CONFIGS.get(map_id or '') or {}, entry)}


def clear_floor_calib(map_id):
    if map_id in FLOOR_CALIB:
        FLOOR_CALIB.pop(map_id, None)
        save_floor_calib()
    return {'ok': True}


def normalize_log_name(raw):
    key = str(raw or '').strip().lower()
    key = key.replace('\\', '/').split('/')[-1]
    key = re.sub(r'\.bundle$', '', key, flags=re.I)
    key = re.sub(r'\.scenespreset\.asset$', '', key, flags=re.I)
    key = re.sub(r'_preset$', '', key, flags=re.I)
    key = re.sub(r'\.preset$', '', key, flags=re.I)
    return key


def map_id_from_log_name(raw):
    key = normalize_log_name(raw)
    if key in LOG_TARGETS:
        return LOG_TARGETS[key]
    compact = re.sub(r'[^a-z0-9]+', '', key)
    if compact == 'groundzero':
        return LOG_TARGETS.get('groundzero', '')
    if compact == 'tarkovstreets':
        return LOG_TARGETS.get('tarkovstreets', '')
    if compact in ('rezervbase', 'reserve'):
        return LOG_TARGETS.get('rezervbase', '')
    if compact in ('factory4day', 'factoryday'):
        return LOG_TARGETS.get('factory_day', '')
    if compact in ('factory4night', 'factorynight'):
        return LOG_TARGETS.get('factory_night', '')
    return ''


# --------------------------------------------------------------------------
# 共享状态
# --------------------------------------------------------------------------
DEFAULT_CONFIG = {
    'screenshot_dir': default_screenshot_dir(),
    'log_dir': '',
    'auto_locate': True,
    'auto_delete': False,
    'auto_delete_all': False,
    'auto_map_switch': True,
    'auto_floor': True,
    'tracking': False,
    'tracking_interval': 5,
    'screenshot_key': 'PrintScreen',
    'screenshot_delay': 0.8,
    'poll_interval': 2,
    # 悬浮地图
    'minimap_visible': True,
    # 默认锁定=鼠标穿透，不挡游戏点击；按锁定热键解锁后才可拖动（会出现琥珀虚线框）
    'minimap_locked': True,
    'minimap_scale': 1.0,
    'minimap_shape': 'square',   # square | circle
    'minimap_position': 'tr',    # tl | tr | bl | br（角点锚，可再叠加像素偏移）
    'minimap_offset_x': 0,       # 相对角点的像素偏移（拖动 / XY 微调写这里）
    'minimap_offset_y': 0,
    # 全局热键
    'hotkey_minimap': 'Ctrl+Shift+M',
    'hotkey_lock': 'Ctrl+Shift+L',
    'hotkey_tracking': 'Ctrl+Shift+T',
    'hotkey_zoom_in': 'Ctrl+Shift+Up',
    'hotkey_zoom_out': 'Ctrl+Shift+Down',
    # 首领刷新监听
    'boss_monitor': True,
    'minimap_boss_row': True,
}


class AppState:
    def __init__(self):
        self.lock = threading.Lock()
        self.config = load_json(CONFIG_FILE, None) or dict(DEFAULT_CONFIG)
        for k, v in DEFAULT_CONFIG.items():
            self.config.setdefault(k, v)
        self.current_map = None
        self.player = None
        self.locate_status = '未启动'
        self.log_status = '未启动'
        self.map_source = 'manual'
        self.last_locate_time = None
        self.in_raid = False
        self.raid_map = None
        self.raid_started_at = None
        self.boss_state = {'ok': False, 'diagnostic': '等待日志', 'bosses': [],
                           'in_raid': False, 'map': '', 'map_id': '', 'has_ai_data': False}
        self.boss_updated_at = 0.0
        self.ui = {'map_id': None, 'floor': None, 'zoom': 1.0, 'filters': {},
                   'show_marker_names': False, 'loot_containers': [], 'loot_loose': [],
                   'follow': True}
        # 每张图最近一次由主界面推过来的 UI 状态（筛选/物资/楼层/缩放）。
        # 日志自动切图时直接恢复，避免小地图短暂「全标记」或丢楼层。
        self.ui_cache = {}

    def location_to_map_id(self):
        return dict(LOG_TARGETS)

    def set_boss_state(self, payload):
        with self.lock:
            self.boss_state = payload or {}
            self.boss_updated_at = time.time()

    def get(self):
        with self.lock:
            return {
                'current_map': self.current_map,
                'player': self.player,
                'locate_status': self.locate_status,
                'log_status': self.log_status,
                'map_source': self.map_source,
                'last_locate_time': self.last_locate_time,
                'in_raid': self.in_raid,
                'raid_map': self.raid_map,
                'raid_started_at': self.raid_started_at,
                'boss': dict(self.boss_state) if self.boss_state else {},
                'floor_calib': floor_calib_summary(self.current_map),
                'ui': dict(self.ui),
                'minimap': {
                    'visible': bool(self.config.get('minimap_visible', True)),
                    'locked': bool(self.config.get('minimap_locked', False)),
                    'scale': float(self.config.get('minimap_scale', 1.0)),
                    'shape': self.config.get('minimap_shape', 'square'),
                    'position': self.config.get('minimap_position', 'tr'),
                    'offset_x': int(self.config.get('minimap_offset_x', 0) or 0),
                    'offset_y': int(self.config.get('minimap_offset_y', 0) or 0),
                    'boss_row': bool(self.config.get('minimap_boss_row', True)),
                },
                'config': dict(self.config),
            }

    def set_ui(self, ui):
        with self.lock:
            incoming_map = str(ui.get('map_id') or '')
            # 日志已经切到新地图后，忽略主页面尚未刷新时投递的旧地图状态。
            # 这样即使主窗口最小化或被系统节流，小地图也能立即跟随日志切图。
            if (incoming_map and self.current_map and
                    incoming_map != str(self.current_map)):
                return
            for k in ('map_id', 'floor', 'zoom', 'filters', 'show_marker_names',
                      'loot_containers', 'loot_loose', 'follow'):
                if k in ui:
                    self.ui[k] = ui[k]
            # 缓存当前图的 UI 状态，日志自动切图回来时能立即恢复筛选/物资/楼层。
            mid = str(self.ui.get('map_id') or '')
            if mid:
                self.ui_cache[mid] = {
                    'floor': self.ui.get('floor'),
                    'zoom': self.ui.get('zoom', 1.0),
                    'filters': dict(self.ui.get('filters') or {}),
                    'show_marker_names': bool(self.ui.get('show_marker_names')),
                    'loot_containers': list(self.ui.get('loot_containers') or []),
                    'loot_loose': list(self.ui.get('loot_loose') or []),
                }

    def set_map(self, map_id, source='manual'):
        with self.lock:
            if self.current_map != map_id:
                self.current_map = map_id
                self.player = None
                # 小地图直接消费后端状态，不能等待主页面下一次 selectMap/syncUi。
                self.ui['map_id'] = map_id
                cached = self.ui_cache.get(str(map_id))
                if cached:
                    self.ui['floor'] = cached.get('floor')
                    self.ui['zoom'] = cached.get('zoom', 1.0)
                    self.ui['filters'] = dict(cached.get('filters') or {})
                    self.ui['show_marker_names'] = bool(cached.get('show_marker_names'))
                    self.ui['loot_containers'] = list(cached.get('loot_containers') or [])
                    self.ui['loot_loose'] = list(cached.get('loot_loose') or [])
                else:
                    self.ui['floor'] = None
                    self.ui['zoom'] = 1.0
                    self.ui['filters'] = default_filters_for_map(map_id)
                    self.ui['show_marker_names'] = False
                    self.ui['loot_containers'] = []
                    self.ui['loot_loose'] = []
            self.map_source = source

    def set_player(self, player):
        with self.lock:
            self.player = player
            self.last_locate_time = time.time()
            # follow=False 表示主界面正在手动查看其它楼层（或关闭了自动换层），
            # 此时不要把小地图的楼层拽回玩家层。
            if (self.config.get('auto_floor', True) and self.ui.get('follow', True)
                    and player.get('floor') is not None):
                self.ui['floor'] = str(player['floor'])

    def set_raid(self, in_raid, map_id=None):
        with self.lock:
            changed = bool(in_raid) != bool(self.in_raid)
            self.in_raid = bool(in_raid)
            if in_raid:
                if changed or self.raid_started_at is None:
                    self.raid_started_at = time.time()
                if map_id:
                    self.raid_map = map_id
            else:
                self.raid_started_at = None
                self.raid_map = None

    def clear_player(self):
        with self.lock:
            self.player = None

    def set_status(self, which, text):
        with self.lock:
            if which == 'locate':
                self.locate_status = text
            else:
                self.log_status = text

    # ---- 悬浮地图 / 热键状态操作 ----
    def toggle_minimap(self):
        with self.lock:
            self.config['minimap_visible'] = not self.config.get('minimap_visible', True)
        self._save()

    def toggle_lock(self):
        with self.lock:
            self.config['minimap_locked'] = not self.config.get('minimap_locked', False)
        self._save()

    def toggle_tracking(self):
        with self.lock:
            self.config['tracking'] = not self.config.get('tracking', False)
        self._save()

    def zoom_minimap(self, factor):
        with self.lock:
            s = float(self.config.get('minimap_scale', 1.0)) * factor
            self.config['minimap_scale'] = max(0.5, min(3.0, s))
        self._save()

    # ---- 悬浮图位置偏移（拖动 / XY 微调共用一个来源）----
    def nudge_minimap(self, dx, dy):
        with self.lock:
            ox = int(self.config.get('minimap_offset_x', 0) or 0) + int(dx)
            oy = int(self.config.get('minimap_offset_y', 0) or 0) + int(dy)
            self.config['minimap_offset_x'] = ox
            self.config['minimap_offset_y'] = oy
        self._save()
        return ox, oy

    def set_minimap_offset(self, dx, dy, save=True):
        with self.lock:
            self.config['minimap_offset_x'] = int(dx)
            self.config['minimap_offset_y'] = int(dy)
        if save:
            self._save()

    def reset_minimap_offset(self):
        self.set_minimap_offset(0, 0)

    def set_config(self, payload):
        hotkey_changed = False
        with self.lock:
            for k, v in payload.items():
                if k in DEFAULT_CONFIG:
                    self.config[k] = v
                    if k.startswith('hotkey_'):
                        hotkey_changed = True
        self._save()
        if hotkey_changed and HOTKEYS is not None:
            HOTKEYS.rebuild()

    def _save(self):
        try:
            with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


STATE = AppState()

# 真透明分层悬浮小地图（Win32 UpdateLayeredWindow + PIL）。
# 与旧 Edge 悬浮窗不同：无窗口边框、背景逐像素透明、可看穿下方、始终置顶。
try:
    from minimap_overlay import LayeredMinimap
    _HAS_OVERLAY = True
except Exception:
    LayeredMinimap = None
    _HAS_OVERLAY = False

# 首领刷新监听（移植自 tarkov-boss 的日志解析）
try:
    import boss_monitor
    _HAS_BOSS = True
except Exception as _boss_exc:  # 缺模块时不影响主功能
    boss_monitor = None
    _HAS_BOSS = False
    print('boss_monitor 加载失败：', _boss_exc)
MINIMAP = None  # 在 run_app() 中初始化
HOTKEYS = None  # 当前 HotkeyListener 实例（设置页改快捷键后要通知它重注册）
_MAIN_WINDOW_GONE = threading.Event()


# --------------------------------------------------------------------------
# 截图监听
# --------------------------------------------------------------------------
def is_screenshot_candidate(name):
    return bool(re.search(r'\.(png|jpe?g|webp)$', name, re.I)) and parse_screenshot_name(name) is not None


def locate_from_name(name):
    coords = parse_screenshot_name(name)
    if not coords:
        return None
    map_id = STATE.get()['current_map']
    cal = LOCATOR_CONFIGS.get(map_id or '')
    if not cal:
        return {'error': '当前地图未校准，无法定位。'}
    pt = world_point_to_map(cal, coords['x'], coords['z'])
    if not pt:
        return {'error': '坐标映射失败。'}
    floor, floor_from = _floor_detect(cal, coords['y'], coords['x'], coords['z'], map_id)
    heading = map_heading_from_quat(cal, coords.get('quat'))
    return {
        'x': pt['x'], 'y': pt['y'], 'floor': floor, 'floorFrom': floor_from,
        'gameX': coords['x'], 'gameY': coords['y'], 'gameZ': coords['z'],
        'heading': heading,
        'time': time.time(),
    }


class ScreenshotWatcher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.last_signature = None
        self._dir_mtime = None

    def run(self):
        STATE.set_status('locate', '监听已启动')
        while True:
            try:
                self.scan()
            except Exception as e:
                STATE.set_status('locate', '截图监听出错：' + str(e))
            time.sleep(float(STATE.get()['config'].get('poll_interval', 2)))

    def scan(self):
        st = STATE.get()
        cfg = st['config']
        if not cfg.get('auto_locate'):
            STATE.set_status('locate', '自动定位已关闭')
            return
        d = cfg.get('screenshot_dir', '')
        if not d or not os.path.isdir(d):
            STATE.set_status('locate', '截图目录未设置或不存在')
            return
        # 目录没变化就不再逐个扫描：截图多的时候每 2 秒 stat 上千个文件会明显吃 CPU
        try:
            dir_mtime = os.stat(d).st_mtime_ns
        except OSError:
            dir_mtime = None
        if dir_mtime is not None and dir_mtime == self._dir_mtime and self.last_signature:
            return
        self._dir_mtime = dir_mtime
        try:
            names = []
            with os.scandir(d) as it:
                for entry in it:
                    try:
                        if entry.is_file():
                            names.append(entry.name)
                    except OSError:
                        continue
        except Exception as e:
            STATE.set_status('locate', '读取截图目录失败：' + str(e))
            return
        candidates = [n for n in names if is_screenshot_candidate(n)]
        if not candidates:
            STATE.set_status('locate', '监听中，暂无可识别截图')
            return
        try:
            latest = max(candidates, key=lambda n: os.path.getmtime(os.path.join(d, n)))
        except Exception:
            return
        if latest == self.last_signature:
            return
        self.last_signature = latest
        result = locate_from_name(latest)
        if result is None:
            STATE.set_status('locate', '读取到截图，但坐标不属于当前地图或地图未校准')
            return
        if 'error' in result:
            STATE.set_status('locate', result['error'])
            return
        STATE.set_player(result)
        t = time.strftime('%H:%M:%S')
        # 带上识别到的楼层，方便确认自动换层是否生效（尤其是夹层/楼梯场景）。
        try:
            tag = ' · %s层（高度 %.1f）' % (result.get('floor'), float(result.get('gameY')))
        except (TypeError, ValueError):
            tag = ''
        if cfg.get('auto_delete_all'):
            self.delete_all(d, latest)
            STATE.set_status('locate', '已定位并删除全部截图 ' + t + tag)
        elif cfg.get('auto_delete'):
            self.delete_one(d, latest)
            STATE.set_status('locate', '已定位并删除截图 ' + t + tag)
        else:
            STATE.set_status('locate', '已定位最新截图 ' + t + tag)

    def delete_one(self, d, name):
        # 只删这一张。删失败（游戏句柄还没释放）也不要清签名，
        # 否则下一轮会重复定位同一张图。
        try:
            os.remove(os.path.join(d, name))
        except Exception:
            pass

    def delete_all(self, d, keep=None):
        # 只删“游戏截图命名格式”的文件，并且跳过 2 秒内刚写入的：
        # 避免误删用户放进去的其他图片，也避开游戏还在落盘的那一张。
        now = time.time()
        try:
            for n in os.listdir(d):
                if n == keep:
                    continue
                if not is_screenshot_candidate(n):
                    continue
                p = os.path.join(d, n)
                try:
                    if now - os.path.getmtime(p) < 2.0:
                        continue
                    os.remove(p)
                except Exception:
                    pass
        except Exception:
            pass


# --------------------------------------------------------------------------
# 日志监听
# --------------------------------------------------------------------------
def find_application_logs(log_dir, depth=0, out=None, maxdepth=6):
    if out is None:
        out = []
    if depth > maxdepth:
        return out
    try:
        entries = os.listdir(log_dir)
    except Exception:
        return out
    for name in entries:
        p = os.path.join(log_dir, name)
        if os.path.isfile(p):
            if re.search(r'application(?:_\d+)?\.log$', name, re.I):
                out.append(p)
        elif os.path.isdir(p):
            find_application_logs(p, depth + 1, out, maxdepth)
    return out


class LogWatcher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.file = None
        self.offset = 0
        self.last_switch_at = 0
        self.carry = ''
        self._session = None

    def run(self):
        STATE.set_status('log', '监听已启动')
        while True:
            try:
                self.scan()
            except Exception as e:
                STATE.set_status('log', '日志监听出错：' + str(e))
            time.sleep(float(STATE.get()['config'].get('poll_interval', 2)))

    def scan(self):
        cfg = STATE.get()['config']
        if not cfg.get('auto_map_switch'):
            STATE.set_status('log', '自动切图已关闭')
            return
        d = cfg.get('log_dir', '')
        if not d or not os.path.isdir(d):
            STATE.set_status('log', '日志目录未设置或不存在')
            return
        # 先只看会话目录名（一次 listdir），会话没变就不递归遍历整棵树，
        # 否则玩久了 Logs 下几百个文件每 2 秒走一遍，白白占 CPU。
        try:
            sessions = [n for n in os.listdir(d)
                        if n.startswith('log_') and os.path.isdir(os.path.join(d, n))]
        except OSError:
            sessions = []
        newest = max(sessions) if sessions else None
        if newest and newest == self._session and self.file and os.path.exists(self.file):
            files = [self.file]
        else:
            files = find_application_logs(d)
            self._session = newest
        if not files:
            STATE.set_status('log', '未找到 application 日志')
            return
        try:
            latest = max(files, key=lambda f: (os.path.getmtime(f), os.path.getsize(f)))
        except Exception:
            return
        if latest != self.file:
            self.file = latest
            self.offset = os.path.getsize(latest)
            self.carry = ''
            STATE.set_status('log', '监听日志：' + os.path.basename(latest))
            self.bootstrap_state(latest)
            return
        try:
            size = os.path.getsize(self.file)
        except Exception:
            self.file = None
            return
        if size < self.offset:
            self.offset = size
            self.carry = ''
            return
        if size == self.offset:
            return
        start = self.offset
        if size - start > 200000:
            start = size - 200000
        try:
            with open(self.file, 'r', encoding='utf-8', errors='ignore') as f:
                f.seek(start)
                chunk = f.read()
        except Exception:
            return
        self.offset = size
        self.parse(chunk)

    def bootstrap_state(self, path):
        """工具在战局中途启动时，用日志尾部还原当前地图和是否在战局内。"""
        try:
            size = os.path.getsize(path)
            start = max(0, size - 500000)
            with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                f.seek(start)
                text = f.read()
        except Exception:
            return
        last_start = -1
        last_profile = -1
        last_scene = None
        for idx, line in enumerate(text.splitlines()):
            if re.search(r'\b(?:GameStarted|PlayerSpawnEvent|GameRunned):', line):
                last_start = idx
            elif 'PrepareSelectedProfileLocally' in line:
                last_profile = idx
            sm = re.search(r'scene preset path:maps/([^\s]+?)_preset\.bundle', line, re.I)
            if sm:
                last_scene = sm.group(1)
        if last_scene:
            target = map_id_from_log_name(last_scene)
            if target and STATE.get()['config'].get('auto_map_switch'):
                STATE.set_map(target, source='logs')
        STATE.set_raid(last_start > last_profile, STATE.get()['current_map'])

    def parse(self, text):
        merged = self.carry + text
        lines = merged.splitlines()
        # splitlines() 不保留末尾换行。只有确实没有换行结尾时，最后一项才是半行；
        # 旧逻辑无条件跳过最后一项，单行写入的 scene preset 会被漏掉。
        complete = merged.endswith('\n') or merged.endswith('\r')
        self.carry = '' if complete else (lines.pop() if lines else '')
        for line in lines:
            # 战局开始/结束由 application 日志里的明确事件驱动。
            if re.search(r'\b(?:GameStarted|PlayerSpawnEvent|GameRunned):', line):
                STATE.set_raid(True, STATE.get()['current_map'])
            elif 'PrepareSelectedProfileLocally' in line:
                STATE.set_raid(False)
            m = re.search(r'scene preset path:maps/([^\s]+?)_preset\.bundle', line, re.I)
            if m:
                self.detect(m.group(1))
                continue
            m = re.search(r'TRACE-NetworkGameCreate\s+profileStatus:.*?\bLocation:\s*([^,\']+)', line, re.I)
            if m and time.time() - self.last_switch_at > 5:
                self.detect(m.group(1))
        if len(self.carry) > 8192:
            self.carry = self.carry[-8192:]

    def detect(self, raw_name):
        target = map_id_from_log_name(raw_name)
        if not target:
            return
        cur = STATE.get()['current_map']
        if target == cur:
            return
        self.last_switch_at = time.time()
        label = LOG_LABELS.get(target, '新地图')
        STATE.set_map(target, source='logs')
        STATE.set_status('log', '日志检测到进入「%s」，已自动切换地图' % label)


# --------------------------------------------------------------------------
# 追踪模式（模拟游戏截图键）
# --------------------------------------------------------------------------
class TrackingThread(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)

    def run(self):
        was_in_raid = False
        while True:
            cfg = STATE.get()['config']
            st = STATE.get()
            if cfg.get('tracking'):
                if st.get('in_raid'):
                    key = cfg.get('screenshot_key', 'PrintScreen')
                    if not was_in_raid:
                        # 进图后再等一小段，避开读图/出生保护阶段。
                        delay = max(0.2, min(10.0, float(cfg.get('screenshot_delay') or 0.8)))
                        STATE.set_status('locate', '已进入战局，%.1f 秒后开始追踪截图' % delay)
                        time.sleep(delay)
                        if not STATE.get()['config'].get('tracking'):
                            was_in_raid = False
                            continue
                    if send_key(key):
                        STATE.set_status('locate', '战局内追踪截图（每 %ss）' %
                                         (cfg.get('tracking_interval') or 5))
                    interval = max(1, float(cfg.get('tracking_interval') or 5))
                    was_in_raid = True
                else:
                    if was_in_raid:
                        STATE.set_status('locate', '已离开战局，追踪截图已暂停')
                    interval = 1
                    was_in_raid = False
            else:
                interval = 2
                was_in_raid = False
            time.sleep(interval)


# --------------------------------------------------------------------------
# 悬浮窗控制（Edge --app 窗口 + win32 置顶/穿透/定位）
# --------------------------------------------------------------------------
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x20
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
MINIMAP_TITLE = '悬浮地图'
MAIN_TITLE = '塔科夫本地地图定位工具'

# 64 位进程下，把 -1/-2 这类特殊 HWND 常量按 C int 传参会使高 32 位错乱，
# SetWindowPos 会静默失败（错误 1400）。显式声明参数类型修复。
_u32 = ctypes.windll.user32
_u32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int,
                              ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
_u32.SetWindowPos.restype = ctypes.c_bool


def find_edge():
    for p in (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
              r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'):
        if os.path.exists(p):
            return p
    return 'msedge'


def find_window_by_title(title):
    try:
        return ctypes.windll.user32.FindWindowW(None, title)
    except Exception:
        return 0


def set_topmost(hwnd, top):
    try:
        ctypes.windll.user32.SetWindowPos(hwnd, HWND_TOPMOST if top else HWND_NOTOPMOST,
                                          0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
    except Exception:
        pass


def set_click_through(hwnd, enable):
    try:
        user32 = ctypes.windll.user32
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enable:
            ex = ex | WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE
        else:
            ex = ex & ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
    except Exception:
        pass


WS_EX_TOOLWINDOW = 0x80
LWA_COLORKEY = 0x1
MAGIC_COLORREF = 0x00030201  # CSS rgb(1,2,3) → COLORREF


def set_overlay_transparent(hwnd):
    """把悬浮窗设为真 overlay：不出现在 Alt+Tab、背景色透明、鼠标穿透。"""
    try:
        user32 = ctypes.windll.user32
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        ex = ex | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        user32.SetLayeredWindowAttributes(hwnd, MAGIC_COLORREF, 0, LWA_COLORKEY)
    except Exception:
        pass


# 只结束本程序自己拉起来的 Edge，绝不 taskkill /IM msedge.exe，
# 否则用户自己开着的浏览器标签会被一起杀掉。
_EDGE_PROCS = []


def launch_edge_app(url, profile_name, size=(320, 320)):
    edge = find_edge()
    profile = os.path.join(EDGE_PROFILE_ROOT, profile_name)
    try:
        os.makedirs(profile, exist_ok=True)
    except OSError:
        pass
    args = [edge, '--app=' + url,
            '--window-size=%d,%d' % (size[0], size[1]),
            '--user-data-dir=' + profile,
            '--no-first-run', '--no-default-browser-check', '--new-window']
    try:
        proc = subprocess.Popen(args, shell=False,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _EDGE_PROCS.append(proc)
        return proc
    except Exception:
        return None


class MinimapApi:
    """暴露给悬浮窗前端 JS 调用的接口（HTTP fallback 也走 /api/minimap/*）。"""

    def toggle_lock(self):
        STATE.toggle_lock()

    def zoom(self, factor):
        STATE.zoom_minimap(float(factor))

    def close(self):
        with STATE.lock:
            STATE.config['minimap_visible'] = False
        STATE._save()

    def move_by(self, dx, dy):
        """XY 微调：改的是「相对角点的偏移」，直接落到分层窗口，不会下一帧被弹回。"""
        STATE.nudge_minimap(dx, dy)
        self._sync_overlay()

    def _sync_overlay(self):
        if MINIMAP is None:
            return
        try:
            st = STATE.get()
            MINIMAP.update_state(st.get('ui'), st.get('player'),
                                 st.get('minimap') or {}, st.get('boss'))
        except Exception:
            pass


class WindowController(threading.Thread):
    """轮询 STATE，用 win32 同步 Edge 悬浮窗显示/隐藏/缩放/形状/位置/穿透。"""

    def __init__(self):
        super().__init__(daemon=True)
        self.hwnd = None

    def run(self):
        last = None
        while True:
            try:
                st = STATE.get()['minimap']
                sig = (st['visible'], st['locked'], round(st['scale'], 2), st['shape'], st['position'])
                if sig != last or self.hwnd is None:
                    last = sig
                    self.apply(st)
                elif st['visible'] and self.hwnd and self._drifted(st):
                    # Edge 启动/恢复时可能自行挪动窗口，检测到漂移就钉回四角
                    self.apply(st)
            except Exception:
                pass
            time.sleep(0.5)

    def _drifted(self, st):
        try:
            import ctypes.wintypes as wt
            u = ctypes.windll.user32
            r = wt.RECT()
            if not u.GetWindowRect(self.hwnd, ctypes.byref(r)):
                return True
            size = int(320 * st['scale'])
            sw = u.GetSystemMetrics(0)
            sh = u.GetSystemMetrics(1)
            pos_name = st.get('position') if st.get('position') in ('tl', 'tr', 'bl', 'br') else 'tr'
            exp = {'tl': (0, 0), 'tr': (sw - size, 0),
                   'bl': (0, sh - size), 'br': (sw - size, sh - size)}[pos_name]
            return abs(r.left - exp[0]) > 4 or abs(r.top - exp[1]) > 4
        except Exception:
            return False

    def apply(self, st):
        user32 = ctypes.windll.user32
        hwnd = find_window_by_title(MINIMAP_TITLE)
        if not hwnd:
            self.hwnd = None
            return
        self.hwnd = hwnd
        size = int(320 * st['scale'])
        try:
            if st['visible']:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW
                set_topmost(hwnd, True)
            else:
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
        except Exception:
            pass
        # 始终四角定位（position 只支持 tl/tr/bl/br，默认 tr，不可拖动）
        pos_name = st.get('position') if st.get('position') in ('tl', 'tr', 'bl', 'br') else 'tr'
        try:
            sw = user32.GetSystemMetrics(0)
            sh = user32.GetSystemMetrics(1)
            pos = {'tl': (0, 0), 'tr': (sw - size, 0),
                   'bl': (0, sh - size), 'br': (sw - size, sh - size)}[pos_name]
            user32.SetWindowPos(hwnd, HWND_TOPMOST, pos[0], pos[1], size, size, SWP_NOACTIVATE)
        except Exception:
            pass
        try:
            # 真 overlay：透明背景 + 鼠标穿透 + 不可 Alt+Tab 切换
            set_overlay_transparent(hwnd)
        except Exception:
            pass


# --------------------------------------------------------------------------
# HTTP 服务
# --------------------------------------------------------------------------
def rewrite_map_data(map_id):
    path = os.path.join(DATA_DIR, 'map_%s.json' % map_id)
    data = load_json(path, None)
    if not data:
        return None
    cfg = data.get('config') or {}
    for floor in (cfg.get('floors') or []):
        src = floor.get('src') or ''
        if src:
            floor['src'] = '/assets/maps/%s/%s' % (map_id, os.path.basename(src))
    for mk in (cfg.get('markers') or []):
        icon = mk.get('icon') or ''
        if icon.startswith('/uploads/mapIcon/'):
            mk['icon'] = '/assets/icons/' + os.path.basename(icon)
        mk['image_urls'] = ['/proxy/u/infoImg/' + os.path.basename(u) for u in (mk.get('image_urls') or [])]
        if mk.get('image_url'):
            mk['image_url'] = '/proxy/u/infoImg/' + os.path.basename(mk['image_url'])
    return data


def rewrite_boss(b):
    """boss 数据里的图片 URL 转本地/代理路径。"""
    out = dict(b)
    if out.get('avatar'):
        # boss 头像已预下载到 assets/boss/
        out['avatar'] = '/assets/boss/' + os.path.basename(out['avatar'])
    for item in (out.get('equipment') or []):
        if item.get('image'):
            item['image'] = '/proxy/u/base/' + os.path.basename(item['image'])
    for gun in (out.get('firearms') or []):
        if gun.get('image'):
            gun['image'] = '/proxy/u/base/' + os.path.basename(gun['image'])
        for ammo in (gun.get('ammo') or []):
            if ammo.get('image'):
                ammo['image'] = '/proxy/u/base/' + os.path.basename(ammo['image'])
    return out


def fetch_and_cache(url, local_path):
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read()
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        with open(local_path, 'wb') as f:
            f.write(data)
        return data
    except Exception:
        return None


class Handler(BaseHTTPRequestHandler):
    # 长连接：前端每 900ms 轮询一次，若每次新建 TCP 连接会堆积大量 TIME_WAIT，
    # 几小时后端口耗尽，页面就“像是卡死了”。用 HTTP/1.1 + Content-Length 复用连接。
    protocol_version = 'HTTP/1.1'
    timeout = 30

    def log_message(self, *args):
        pass

    def log_error(self, *args):
        # 浏览器关闭连接 / 长连接超时都是正常现象，不必往控制台刷堆栈
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError, OSError):
            pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, ctype):
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except Exception:
            self._send(404, 'not found', 'text/plain')
            return
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        p = parsed.path
        if p == '/' or p == '/index.html':
            return self._send_file(os.path.join(STATIC_DIR, 'index.html'), 'text/html; charset=utf-8')
        if p == '/floating':
            return self._send_file(os.path.join(STATIC_DIR, 'floating.html'), 'text/html; charset=utf-8')
        if p.startswith('/assets/'):
            return self._serve_asset(p)
        if p.startswith('/static/'):
            rel = p[len('/static/'):]
            safe = os.path.normpath(rel).lstrip('/\\')
            fpath = os.path.join(STATIC_DIR, safe)
            if not fpath.startswith(STATIC_DIR):
                return self._send(403, 'forbidden')
            ctype = 'text/css' if rel.endswith('.css') else ('application/javascript' if rel.endswith('.js') else 'application/octet-stream')
            return self._send_file(fpath, ctype)
        if p.startswith('/data/'):
            rel = p[len('/data/'):]
            return self._send_file(os.path.join(DATA_DIR, os.path.basename(rel)), 'application/json; charset=utf-8')
        if p == '/api/state':
            return self._send(200, STATE.get())
        if p == '/api/maps':
            return self._send(200, MAPS_LIST)
        if p == '/api/keys/search':
            q = urllib.parse.parse_qs(parsed.query).get('q', [''])[0].strip()
            if not q:
                return self._send(200, [])
            ql = q.lower()
            results = [k for k in KEYS_INDEX if ql in k['title'].lower() or ql in k['map_name'].lower()]
            return self._send(200, results[:20])
        if p.startswith('/api/boss/'):
            boss_id = p[len('/api/boss/'):].strip()
            b = BOSS_DATA.get(boss_id)
            if not b:
                return self._send(404, {'error': 'boss not found'})
            out = rewrite_boss(b)
            if _HAS_BOSS:
                roles = boss_monitor.BOSS_ID_ROLES.get(boss_id) or []
                out['live'] = boss_monitor.live_for_roles(STATE.get().get('boss'), roles)
                out['live_supported'] = bool(roles)
                out['live_roles'] = roles
            return self._send(200, out)
        if p == '/api/boss-status':
            st = STATE.get()
            payload = dict(st.get('boss') or {})
            if _HAS_BOSS:
                payload['logging'] = boss_monitor.logging_state(st['config'].get('log_dir') or '')
            return self._send(200, payload)
        if p == '/api/floor/calib':
            st = STATE.get()
            map_id = str(st.get('current_map') or '')
            return self._send(200, {'map_id': map_id,
                                    'calib': floor_calib_summary(map_id),
                                    'player': st.get('player')})
        if p == '/api/logging/state':
            if not _HAS_BOSS:
                return self._send(200, {'found': False, 'message': 'BOSS 模块未加载'})
            return self._send(200, boss_monitor.logging_state(STATE.get()['config'].get('log_dir') or ''))
        if p.startswith('/api/map/'):
            map_id = p[len('/api/map/'):].strip()
            data = rewrite_map_data(map_id)
            if not data:
                return self._send(404, {'error': 'map not found'})
            return self._send(200, data)
        if p == '/api/config':
            return self._send(200, STATE.get()['config'])
        if p == '/api/hotkeys/state':
            st = HOTKEYS.status() if HOTKEYS is not None else {}
            return self._send(200, {'hotkeys': st,
                                    'alive': bool(HOTKEYS and HOTKEYS.is_alive())})
        if p == '/api/hotkeys/reload':
            if HOTKEYS is not None:
                HOTKEYS.rebuild()
            return self._send(200, {'ok': True})
        if p == '/api/detect-dirs':
            return self._send(200, detect_dirs())
        if p.startswith('/proxy/u/'):
            return self._proxy_upload(p[len('/proxy/u/'):])
        if p == '/api/locate/once':
            key = STATE.get()['config'].get('screenshot_key', 'PrintScreen')
            ok = send_key(key)
            return self._send(200, {'ok': ok, 'key': key})
        if p == '/api/minimap/stats':
            return self._send(200, MINIMAP.stats if MINIMAP is not None else {})
        if p == '/api/minimap/toggle':
            STATE.toggle_minimap()
            return self._send(200, STATE.get()['minimap'])
        if p == '/api/minimap/lock':
            STATE.toggle_lock()
            return self._send(200, STATE.get()['minimap'])
        if p == '/api/minimap/close':
            with STATE.lock:
                STATE.config['minimap_visible'] = False
            STATE._save()
            return self._send(200, STATE.get()['minimap'])
        if p == '/api/minimap/move':
            q = urllib.parse.parse_qs(parsed.query)
            try:
                dx = int(float(q.get('dx', ['0'])[0]))
                dy = int(float(q.get('dy', ['0'])[0]))
            except Exception:
                dx = dy = 0
            MinimapApi().move_by(dx, dy)
            return self._send(200, {'ok': True, 'minimap': STATE.get()['minimap']})
        if p == '/api/minimap/nudge':
            q = urllib.parse.parse_qs(parsed.query)
            try:
                dx = int(float(q.get('dx', ['0'])[0]))
                dy = int(float(q.get('dy', ['0'])[0]))
            except Exception:
                dx = dy = 0
            MinimapApi().move_by(dx, dy)
            return self._send(200, {'ok': True, 'minimap': STATE.get()['minimap']})
        if p == '/api/minimap/offset/reset':
            STATE.reset_minimap_offset()
            MinimapApi()._sync_overlay()
            return self._send(200, {'ok': True, 'minimap': STATE.get()['minimap']})
        if p == '/api/minimap/zoom':
            q = urllib.parse.parse_qs(parsed.query)
            try:
                factor = float(q.get('factor', ['1.2'])[0])
            except Exception:
                factor = 1.2
            STATE.zoom_minimap(factor)
            return self._send(200, STATE.get()['minimap'])
        return self._send(404, {'error': 'not found'})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        p = parsed.path
        length = int(self.headers.get('Content-Length') or 0)
        body = b''
        if length:
            body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode('utf-8')) if body else {}
        except Exception:
            payload = {}
        if p == '/api/config':
            STATE.set_config(payload)
            return self._send(200, STATE.get()['config'])
        if p == '/api/map/select':
            map_id = str(payload.get('map_id') or '')
            if map_id:
                STATE.set_map(map_id, source='manual')
            return self._send(200, STATE.get())
        if p == '/api/ui/state':
            STATE.set_ui(payload)
            # 主界面缩放/筛选变化时立即推给分层小地图，不等待后台同步轮询。
            if MINIMAP is not None:
                st = STATE.get()
                MINIMAP.update_state(st.get('ui'), st.get('player'),
                                     st.get('minimap') or {}, st.get('boss'))
            return self._send(200, STATE.get()['ui'])
        if p == '/api/locate/test':
            key = str(payload.get('key') or STATE.get()['config'].get('screenshot_key', 'PrintScreen'))
            vk = parse_key(key)
            return self._send(200, {'key': key, 'valid': vk is not None})
        if p == '/api/logging/enable':
            if not _HAS_BOSS:
                return self._send(200, {'ok': False, 'message': 'BOSS 模块未加载'})
            r = boss_monitor.enable_ai_trace(STATE.get()['config'].get('log_dir') or '')
            r['state'] = boss_monitor.logging_state(STATE.get()['config'].get('log_dir') or '')
            return self._send(200, r)
        if p == '/api/logging/restore':
            if not _HAS_BOSS:
                return self._send(200, {'ok': False, 'message': 'BOSS 模块未加载'})
            r = boss_monitor.restore_logging(STATE.get()['config'].get('log_dir') or '')
            r['state'] = boss_monitor.logging_state(STATE.get()['config'].get('log_dir') or '')
            return self._send(200, r)
        if p == '/api/floor/calibrate':
            map_id = str(payload.get('map_id') or STATE.get()['current_map'] or '')
            floor = payload.get('floor')
            player = STATE.get().get('player') or {}
            gx = payload.get('x', player.get('gameX'))
            gy = payload.get('y', player.get('gameY'))
            gz = payload.get('z', player.get('gameZ'))
            if gx is None or gy is None or gz is None:
                return self._send(200, {'ok': False,
                                        'message': '还没有定位坐标，先按一次截图键'})
            r = add_floor_sample(map_id, floor, gx, gy, gz)
            if r.get('ok'):
                # 重新按新的标定算一遍当前位置，让界面立刻跳到正确楼层
                cal = LOCATOR_CONFIGS.get(map_id) or {}
                found, source = _floor_detect(cal, gy, gx, gz, map_id)
                r['detected'] = found
                r['source'] = source
                if player:
                    # 标定就是“用户说了算”，立刻按新标定重算当前位置
                    STATE.set_player(dict(player, floor=found, floorFrom=source))
            return self._send(200, r)
        if p == '/api/floor/calibrate/clear':
            map_id = str(payload.get('map_id') or STATE.get()['current_map'] or '')
            r = clear_floor_calib(map_id)
            r['calib'] = floor_calib_summary(map_id)
            return self._send(200, r)
        return self._send(404, {'error': 'not found'})

    def _serve_asset(self, p):
        rel = p[len('/assets/'):]
        safe = os.path.normpath(rel).lstrip('/\\')
        fpath = os.path.join(ASSETS_DIR, safe)
        if not fpath.startswith(ASSETS_DIR):
            return self._send(403, 'forbidden')
        if not os.path.exists(fpath):
            return self._send(404, 'not found', 'text/plain')
        ctype = {
            '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp',
            '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
        }.get(os.path.splitext(rel)[1].lower(), 'application/octet-stream')
        return self._send_file(fpath, ctype)

    def _proxy_upload(self, rel):
        # rel 形如 "infoImg/xxx.webp" 或 "boss/xxx.webp" 或 "base/xxx.webp"
        safe = os.path.normpath(rel).replace('\\', '/')
        if safe.startswith('/') or '..' in safe:
            return self._send(403, 'forbidden', 'text/plain')
        local = os.path.normpath(os.path.join(IMGCACHE_DIR, *safe.split('/')))
        if not local.startswith(IMGCACHE_DIR):
            return self._send(403, 'forbidden', 'text/plain')
        if os.path.exists(local) and os.path.getsize(local) > 0:
            ctype = self._img_type(safe)
            return self._send_file(local, ctype)
        data = fetch_and_cache(BASE_URL + '/uploads/' + safe, local)
        if data is None:
            return self._send(404, 'fetch failed', 'text/plain')
        self.send_response(200)
        self.send_header('Content-Type', self._img_type(safe))
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _img_type(self, name):
        ext = os.path.splitext(name)[1].lower()
        return {'webp': 'image/webp', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg'}.get(ext.lstrip('.'), 'image/webp')


# --------------------------------------------------------------------------
# 启动
# --------------------------------------------------------------------------
def build_hotkeys(listener):
    global HOTKEYS
    HOTKEYS = listener
    cfg = STATE.get()['config']
    specs = [
        (1, cfg.get('hotkey_minimap'), STATE.toggle_minimap),
        (2, cfg.get('hotkey_lock'), STATE.toggle_lock),
        (3, cfg.get('hotkey_tracking'), STATE.toggle_tracking),
        (4, cfg.get('hotkey_zoom_in'), lambda: STATE.zoom_minimap(1.2)),
        (5, cfg.get('hotkey_zoom_out'), lambda: STATE.zoom_minimap(1 / 1.2)),
    ]
    for hid, hs, cb in specs:
        listener.register(hid, hs, cb)


def _minimap_sync_loop():
    """把 STATE 的 ui/player/minimap 状态持续推送给分层小地图。"""
    while not _MAIN_WINDOW_GONE.is_set():
        try:
            st = STATE.get()
            if MINIMAP is not None:
                mm = st.get('minimap') or {}
                if mm.get('visible', True):
                    MINIMAP.ensure_started()
                MINIMAP.update_state(st.get('ui'), st.get('player'), mm, st.get('boss'))
        except Exception:
            pass
        time.sleep(0.03)


def _watch_main_window():
    """监视主 Edge 窗口；一旦关闭，触发全局退出（连带关闭小地图）。"""
    # 给 Edge 一点启动时间
    deadline = time.time() + 30
    hwnd = 0
    while time.time() < deadline and not _MAIN_WINDOW_GONE.is_set():
        hwnd = find_window_by_title(MAIN_TITLE)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd:
        # 30 秒内没找到主窗口（例如 Edge 启动失败），不强制退出，避免误杀
        return
    while not _MAIN_WINDOW_GONE.is_set():
        try:
            if not u32_is_window(hwnd):
                _MAIN_WINDOW_GONE.set()
                break
        except Exception:
            pass
        time.sleep(0.5)


def u32_is_window(hwnd):
    return bool(ctypes.windll.user32.IsWindow(hwnd))


def _shutdown_all():
    """关闭所有由本程序创建的窗口与线程，然后退出进程。"""
    global MINIMAP
    try:
        if MINIMAP is not None:
            MINIMAP.stop()
    except Exception:
        pass
    # 只关掉本程序创建的 Edge 窗口进程（按窗口 PID，进程树一起结束）
    pids = set()
    for proc in _EDGE_PROCS:
        try:
            if proc.poll() is None:
                pids.add(proc.pid)
        except Exception:
            pass
    hwnd = find_window_by_title(MAIN_TITLE)
    if hwnd:
        try:
            import ctypes.wintypes as _wt
            pid = _wt.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                pids.add(pid.value)
        except Exception:
            pass
    for pid in pids:
        try:
            subprocess.Popen(['taskkill', '/F', '/T', '/PID', str(pid)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=0x08000000)  # CREATE_NO_WINDOW
        except Exception:
            pass
    time.sleep(0.3)
    os._exit(0)


def _on_minimap_dragged(dx, dy):
    """用户拖完小地图松手：把落点换算好的偏移存进配置，重启后位置不丢。"""
    STATE.set_minimap_offset(dx, dy)


def run_app():
    """启动 Edge --app 主窗口 + 真透明分层小地图（无 Edge 悬浮窗）。"""
    global MINIMAP
    base = 'http://%s:%d' % (HOST, PORT)
    launch_edge_app(base + '/', 'main', size=(1500, 920))

    # 真透明分层小地图
    if _HAS_OVERLAY:
        MINIMAP = LayeredMinimap(
            assets_dir=ASSETS_DIR, data_dir=DATA_DIR,
            on_offset_change=_on_minimap_dragged,
        )
        MINIMAP.start()
        threading.Thread(target=_minimap_sync_loop, daemon=True).start()
    else:
        # Pillow 不可用时退回旧 Edge 悬浮窗，保证功能不丢
        launch_edge_app(base + '/floating', 'mini', size=(320, 320))
        WindowController().start()

    threading.Thread(target=_watch_main_window, daemon=True).start()

    try:
        while not _MAIN_WINDOW_GONE.is_set():
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    _shutdown_all()


def main():
    print('=' * 60)
    print('塔科夫本地地图定位工具')
    print('地址: http://%s:%d' % (HOST, PORT))
    print('截图目录: %s' % STATE.config.get('screenshot_dir', '(未设置)'))
    print('日志目录: %s' % (STATE.config.get('log_dir') or '(未设置，将自动探测)'))
    print('截图按键: %s' % STATE.config.get('screenshot_key', 'PrintScreen'))
    print('全局热键: 开关悬浮图=%s 锁定=%s 开关截图=%s 缩放=%s/%s' % (
        STATE.config.get('hotkey_minimap'), STATE.config.get('hotkey_lock'),
        STATE.config.get('hotkey_tracking'), STATE.config.get('hotkey_zoom_in'),
        STATE.config.get('hotkey_zoom_out')))
    print('=' * 60)

    # 没有配置日志目录时自动探测一次，避免用户忘了填就完全收不到首领信息
    if not STATE.config.get('log_dir'):
        detected = detect_log_dir()
        if detected:
            with STATE.lock:
                STATE.config['log_dir'] = detected
            STATE._save()
            print('已自动探测日志目录：%s' % detected)

    prune_imgcache()
    ScreenshotWatcher().start()
    LogWatcher().start()
    TrackingThread().start()
    if _HAS_BOSS:
        boss_monitor.BossWatcher(STATE, map_labels=LOG_LABELS,
                                 project_point=project_game_point).start()

    hotkeys = HotkeyListener()
    build_hotkeys(hotkeys)
    hotkeys.start()

    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print('端口 %d 已被占用（可能是本程序已经在运行）：%s' % (PORT, exc))
        try:
            ctypes.windll.user32.MessageBoxW(None, u'端口 %d 已被占用，程序可能已经在运行。\n请关掉旧窗口后再试。' % PORT,
                                             u'塔科夫地图', 0x40)
        except Exception:
            pass
        return
    server.daemon_threads = True
    if '--web' in sys.argv:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    else:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        run_app()


if __name__ == '__main__':
    main()
