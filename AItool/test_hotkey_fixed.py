# -*- coding: utf-8 -*-
"""回归测试：修复后的 HotkeyListener 真的能收到全局热键，且改键后立刻生效。"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.join(HERE, '..', 'Project')
sys.path.insert(0, HERE)
sys.path.insert(0, PROJ)

import app  # noqa: E402
from test_hotkey_thread import fire_hotkey, tap, VK_F9  # noqa: E402

VK_F10 = 0x79


def fire_f10():
    tap(0x11)
    tap(0x10)
    tap(VK_F10)
    time.sleep(0.05)
    tap(VK_F10, True)
    tap(0x10, True)
    tap(0x11, True)


def main():
    got = []
    hk = app.HotkeyListener()
    hk.register(911, 'Ctrl+Shift+F9', lambda: got.append('F9'))
    hk.start()
    time.sleep(0.4)
    st = hk.status()
    print('启动状态:', st)
    assert st[911]['ok'], 'Ctrl+Shift+F9 没注册上: %s' % st[911]
    assert hk.is_alive(), '监听线程没起来'

    fire_hotkey()
    time.sleep(0.5)
    print('触发 Ctrl+Shift+F9 后回调:', got)
    assert got == ['F9'], '热键没触发回调（消息仍投错线程？）'
    print('全局热键触发 ✔')

    # 模拟设置页改键：同一个 id 换成 F10，旧 F9 必须失效，新 F10 必须生效
    got2 = []
    hk.register(911, 'Ctrl+Shift+F10', lambda: got2.append('F10'))
    time.sleep(0.3)
    st = hk.status()
    print('改键后状态:', st)
    assert st[911]['ok'] and st[911]['vk'] == VK_F10
    fire_hotkey()
    time.sleep(0.3)
    assert got2 == [], '旧 F9 仍在触发，说明没有反注册'
    fire_f10()
    time.sleep(0.4)
    print('改键后 Ctrl+Shift+F10 回调:', got2)
    assert got2 == ['F10'], '改键没生效'
    print('运行时改键 ✔')

    # 模拟 STATE.set_config 触发的 rebuild 路径
    app.HOTKEYS = hk
    before = app.STATE.get()['config'].get('hotkey_minimap')
    app.STATE.set_config({'hotkey_minimap': before})
    time.sleep(0.3)
    assert hk.status()[911]['ok'], 'rebuild 后热键丢了'
    print('配置保存触发 rebuild ✔')

    print('ALL PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
