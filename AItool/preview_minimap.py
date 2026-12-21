# -*- coding: utf-8 -*-
"""把悬浮小地图渲染成一帧 PNG，用于检查绘制效果（不需要真的开窗口）。

用法：
    python AItool/preview_minimap.py [场景] [形状]
    场景：customs / factory / empty
    形状：square / circle

依赖 AItool/make_test_logs.py 生成的假日志（脚本会自动生成）。
输出：AItool/_preview/<场景>_<形状>.png
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'Project'))

import app  # noqa: E402
import boss_monitor  # noqa: E402
import minimap_overlay as mo  # noqa: E402
import make_test_logs  # noqa: E402

MAPS = {
    'customs': ('56f40101d2720b2a4d8b45d6', 'bigmap', 0.55, 0.80),
    'factory': ('55f2d3fd4bdc2d5f408b4567', 'factory4_night', 0.5, 0.5),
    'empty': ('56f40101d2720b2a4d8b45d6', 'bigmap', None, None),
    'streets': ('5714dc692459777137212e12', 'city', 543.3 / 1260, 715.6 / 1700.4),
    'groundzero': ('653e6760052c01c1c805532f', 'Sandbox', 607.5 / 800, 302.6 / 1100),
    # 真实日志快照（先跑 AItool/snapshot_logs.py 生成）
    'lighthouse': ('5704e4dad2720bb55b8b4567', 'lighthouse', 0.55, 0.55),
}


def _first_floor(map_id):
    path = os.path.join(ROOT, 'Project', 'data', 'map_%s.json' % map_id)
    data = json.load(open(path, encoding='utf-8'))
    floors = (data.get('config') or {}).get('floors') or []
    if not floors:
        return None, 1600.0, 1600.0
    fl = next((f for f in floors if str(f.get('key')) == '1'), floors[0])
    return str(fl.get('key')), float(fl.get('width') or 1600), float(fl.get('height') or 1600)


def main():
    scenario = sys.argv[1] if len(sys.argv) > 1 else 'customs'
    shape = sys.argv[2] if len(sys.argv) > 2 else 'square'
    zoom = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    floor_arg = sys.argv[4] if len(sys.argv) > 4 else None
    map_id, _location, fx, fy = MAPS[scenario]

    if scenario == 'lighthouse':
        log_dir = os.path.join(HERE, '_pointlogs', 'Logs')
        if not os.path.isdir(log_dir):
            print('先运行：python AItool/snapshot_logs.py "2026-12-01 13:16:50"')
            return
    else:
        logs_root = os.path.join(HERE, '_testlogs')
        shutil.rmtree(logs_root, ignore_errors=True)
        make_test_logs.build(logs_root, 'empty' if scenario == 'empty' else scenario)
        log_dir = os.path.join(logs_root, 'Logs')
    mon = boss_monitor.BossMonitor(
        {'bigmap': map_id, 'factory4_night': map_id, 'lighthouse': map_id,
         'city': map_id, 'Sandbox': map_id},
        project_point=app.project_game_point)
    for _ in range(6):
        mon.poll(log_dir)
    summary = mon.summary()

    mm = mo.LayeredMinimap(os.path.join(ROOT, 'Project', 'assets'),
                           os.path.join(ROOT, 'Project', 'data'))
    out_dir = os.path.join(HERE, '_preview')
    os.makedirs(out_dir, exist_ok=True)
    tag = scenario + '_' + shape + ('_z%g' % zoom if zoom != 1.0 else '') + \
        ('_f%s' % floor_arg if floor_arg is not None else '')
    out_path = os.path.join(out_dir, tag + '.png')

    def fake_push(hwnd, image, w, h, position):
        bg_path = out_path.replace('.png', '_raw.png')
        image.save(bg_path)
        # 贴一层棋盘背景，方便看出哪些像素是透明的
        bg = mo.Image.new('RGBA', image.size, (25, 28, 34, 255))
        draw = mo.ImageDraw.Draw(bg)
        step = 16
        for y in range(0, h, step):
            for x in range(0, w, step):
                if (x // step + y // step) % 2 == 0:
                    draw.rectangle([x, y, x + step - 1, y + step - 1],
                                   fill=(34, 38, 46, 255))
        bg.alpha_composite(image)
        bg.save(out_path)
        return True

    mm._push_bitmap = fake_push
    floor_key, W, H = _first_floor(map_id)
    if floor_arg is not None:
        floor_key = str(floor_arg)
    player = None
    if fx is not None:
        player = {'x': W * fx, 'y': H * fy, 'floor': floor_key,
                  'heading': 135.0, 'time': 1.0}
        mm._camera_x = player['x']
        mm._camera_y = player['y']
        mm._camera_heading = 135.0
        mm._camera_heading_valid = True
    ui = {'map_id': map_id, 'floor': floor_key, 'zoom': zoom, 'filters': {},
          'loot_containers': [], 'loot_loose': [], 'show_marker_names': False}
    mm._render_and_update(None, ui, player, 1.0, shape, 'tr', summary)
    print('已输出：%s' % out_path)
    for b in summary['bosses']:
        print('  %-20s %-12s alive=%d points=%d' %
              (b['role'], b['state'], b['alive'], len(b.get('points') or [])))
    print('  PMC', summary.get('pmc'))


if __name__ == '__main__':
    main()
