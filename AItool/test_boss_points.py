# -*- coding: utf-8 -*-
"""用真实日志检查：首领/PMC 坐标能否落到地图上、状态是否对。

用法：python AItool/test_boss_points.py [日志目录]
默认用游戏目录里最新的一次日志会话。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'Project'))

import app  # noqa: E402
import boss_monitor as bm  # noqa: E402

DEFAULT_LOGS = r'D:\Game\TKF\Escape from Tarkov\Logs'


def newest_session(log_dir):
    dirs = [d for d in os.listdir(log_dir) if bm.session_time(d)]
    return os.path.join(log_dir, max(dirs, key=bm.session_time))


def main():
    log_dir = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_LOGS
    if not os.path.isdir(log_dir):
        print('日志目录不存在：', log_dir)
        return 1
    session = newest_session(log_dir)
    print('会话：', os.path.basename(session))

    mon = bm.BossMonitor(app.STATE.location_to_map_id(),
                         project_point=app.project_game_point)
    for _ in range(30):
        mon.poll(log_dir)

    s = mon.summary()
    print('地图：%s (%s) | 在战局：%s | AI 日志：%s'
          % (s['map'], s['map_id'], s['in_raid'], s['has_ai_data']))
    for b in s['bosses']:
        pts = ', '.join('%s/%s@%s' % (p['x'], p['y'], p['floor'])
                        for p in (b['points'] or [])[:4])
        print('  %-12s %-11s alive=%d dead=%d zone=%-14s %s'
              % (b['role'], b['state'], b['alive'], b['dead'], b['zone'], pts))
    pmc = s.get('pmc') or {}
    print('PMC：USEC %d / BEAR %d（计划 %s） 坐标点 %d'
          % (pmc.get('usec', 0), pmc.get('bear', 0),
             ','.join(pmc.get('planned') or []) or '无', len(pmc.get('points') or [])))
    print('地图上的首领红点：%d 个' % len(s.get('boss_points') or []))

    # 检查落点是否都在当前楼层图片范围内
    map_file = os.path.join(ROOT, 'Project', 'data', 'map_%s.json' % s['map_id'])
    if os.path.isfile(map_file):
        cfg = json.load(open(map_file, encoding='utf-8'))['config']
        floors = {str(f['key']): (float(f['width']), float(f['height']))
                  for f in cfg.get('floors') or []}
        bad = 0
        for p in s.get('boss_points') or []:
            wh = floors.get(str(p['floor']))
            if wh is None:
                print('  ! 楼层不存在：', p)
                bad += 1
            elif not (0 <= p['x'] <= wh[0] and 0 <= p['y'] <= wh[1]):
                print('  ! 落点越界：', p)
                bad += 1
        print('落点检查：%s' % ('全部在地图范围内' if not bad else '%d 个异常' % bad))
    else:
        print('（缺少地图配置，跳过落点检查）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
