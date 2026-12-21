# -*- coding: utf-8 -*-
"""对打包后的 TarkovMap.exe 做一次 HTTP + 真实按键冒烟。

覆盖：静态页、XY 微调接口、全局热键注册状态，以及实际按下
Ctrl+Shift+M / L / Down 后配置是否真的变化。测试结束会还原原始配置。
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_hotkey_thread import tap  # noqa: E402

ROOT = os.path.dirname(HERE)
EXE = os.path.join(ROOT, 'TarkovMap.exe')
PORT = 8799
BASE = 'http://127.0.0.1:%d' % PORT


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=2) as r:
        raw = r.read().decode('utf-8', 'replace')
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def post(path, payload):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def press(vk):
    """按下 Ctrl+Shift+VK 再松开，走真实全局热键通路。"""
    ext = vk in (0x25, 0x26, 0x27, 0x28)   # 方向键是扩展键
    tap(0x11)   # Ctrl
    tap(0x10)   # Shift
    tap(vk, ext=ext)
    time.sleep(0.05)
    tap(vk, True, ext=ext)
    tap(0x10, True)
    tap(0x11, True)


def main():
    env = dict(os.environ)
    env['TARKOV_PORT'] = str(PORT)
    original = None
    p = subprocess.Popen([EXE, '--web'], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        cfg = None
        for _ in range(80):
            try:
                cfg = get('/api/config')
                break
            except Exception:
                time.sleep(0.25)
        assert cfg, 'exe 没能在 %d 端口起来' % PORT
        original = dict(cfg)
        print('打包 exe 启动 OK，minimap_locked=%s' % cfg.get('minimap_locked'))
        assert 'minimap_offset_x' in cfg and 'minimap_offset_y' in cfg

        r = get('/api/hotkeys/state')
        assert r.get('alive'), '热键监听线程没运行'
        hk = r['hotkeys']
        bad = {k: v for k, v in hk.items() if not v.get('ok')}
        print('热键注册状态:', {v['hotkey']: v.get('ok') for v in hk.values()})
        assert len(hk) == 5 and not bad, '有全局热键没注册上: %s' % bad
        print('5 个全局热键全部注册成功 ✔')

        html = get('/')
        assert 'nudge-pad' in html and 'btn-minimap-offset-reset' in html, \
            '首页没有位置微调控件（static 没打进包？）'
        assert 'hotkey-status' in html and 'btn-hotkey-reload' in html, \
            '首页没有快捷键状态栏'
        js = get('/static/app.js')
        assert '/api/minimap/nudge' in js and 'refreshHotkeyStatus' in js, \
            'app.js 缺少微调/热键状态逻辑'
        print('首页 + app.js 已含位置微调控件 ✔')

        r = get('/api/minimap/nudge?dx=8&dy=0')
        mm = r['minimap']
        assert mm['offset_x'] == 8 and mm['offset_y'] == 0, 'X 微调失败: %s' % mm
        r = get('/api/minimap/nudge?dx=0&dy=-3')
        mm = r['minimap']
        assert mm['offset_x'] == 8 and mm['offset_y'] == -3, 'Y 微调失败: %s' % mm
        print('XY 微调: X=8 / Y=-3 ✔')

        r = get('/api/minimap/offset/reset')
        mm = r['minimap']
        assert mm['offset_x'] == 0 and mm['offset_y'] == 0, '复位失败: %s' % mm
        assert get('/api/config')['minimap_offset_x'] == 0, '复位没写回配置'
        print('复位并持久化 ✔')

        # --- 真实按键：三个最常被反馈「按了没用」的热键 ---
        time.sleep(0.2)
        vis0 = get('/api/config')['minimap_visible']
        press(0x4D)                       # Ctrl+Shift+M 开关悬浮地图
        time.sleep(0.4)
        vis1 = get('/api/config')['minimap_visible']
        print('Ctrl+Shift+M: visible %s -> %s' % (vis0, vis1))
        assert vis1 != vis0, '开关悬浮地图热键没生效'
        press(0x4D)                       # 再按一次还原
        time.sleep(0.4)
        assert get('/api/config')['minimap_visible'] == vis0

        lock0 = get('/api/config')['minimap_locked']
        press(0x4C)                       # Ctrl+Shift+L 锁定/解锁
        time.sleep(0.4)
        lock1 = get('/api/config')['minimap_locked']
        print('Ctrl+Shift+L: locked %s -> %s' % (lock0, lock1))
        assert lock1 != lock0, '锁定热键没生效'

        scale0 = get('/api/config')['minimap_scale']
        press(0x28)                       # Ctrl+Shift+Down 缩小
        time.sleep(0.4)
        scale1 = get('/api/config')['minimap_scale']
        print('Ctrl+Shift+Down: scale %s -> %s' % (scale0, scale1))
        assert scale1 < scale0, '缩小热键没生效'
        print('三个全局热键真实按键全部生效 ✔')

        print('ALL PASS')
        return 0
    finally:
        # 还原用户配置，测试不能留下脏数据
        if original:
            try:
                post('/api/config', original)
            except Exception:
                pass
        p.terminate()
        try:
            p.wait(timeout=5)
        except Exception:
            p.kill()


if __name__ == '__main__':
    sys.exit(main())
