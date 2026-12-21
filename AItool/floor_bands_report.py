"""按地图统计真实日志里 AI 的 Y 高度分布，用来核对 floorBands 是否合理。

用法：python AItool/floor_bands_report.py
"""
import collections
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.join(os.path.dirname(HERE), 'Project')
sys.path.insert(0, PROJ)

import app  # noqa: E402

LOG_DIR = r'D:\Game\TKF\Escape from Tarkov\Logs'
POS_RE = re.compile(r'pos:\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)')


def session_map(path):
    """从 application 日志里的 scene preset 判断这张图。"""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                m = re.search(r'scene preset path:maps/(\w+?)_preset', line)
                if m:
                    return m.group(1)
    except Exception:
        pass
    return None


def main():
    stats = collections.defaultdict(list)
    for sess in sorted(glob.glob(os.path.join(LOG_DIR, 'log_*'))):
        apps = glob.glob(os.path.join(sess, '*application_000.log'))
        if not apps:
            continue
        loc = session_map(apps[0])
        if not loc:
            continue
        for f in glob.glob(os.path.join(sess, '*aiData_000.log')):
            with open(f, 'r', encoding='utf-8', errors='replace') as fh:
                for line in fh:
                    m = POS_RE.search(line)
                    if m:
                        stats[loc].append(float(m.group(2)))

    by_loc = {}
    for m in app.MAPS_LIST:
        by_loc[m['id']] = m
    for loc, ys in sorted(stats.items(), key=lambda kv: -len(kv[1])):
        ys.sort()
        mid = app.LOG_TARGETS.get(loc)
        name = (by_loc.get(mid) or {}).get('name') or loc
        cal = app.LOCATOR_CONFIGS.get(mid or '') or {}
        bands = cal.get('floorBands')
        print('\n== %s  (%s)  samples=%d  y=%.1f..%.1f  中位 %.1f' %
              (name, loc, len(ys), ys[0], ys[-1], ys[len(ys) // 2]))
        hist = collections.Counter(int(round(y)) for y in ys)
        print('   按 1m 分桶：', ' '.join('%d:%d' % kv for kv in sorted(hist.items())))
        if bands:
            print('   bands:', ' '.join('%s<=%s' % (b.get('floor'), b.get('maxY'))
                                        for b in bands))
            dist = collections.Counter()
            for y in ys:
                dist[app.floor_from_height(cal, y)] += 1
            print('   现有 bands 判定分布：', dict(dist))
        else:
            print('   bands: 无（用 zones/fallback）')
            dist = collections.Counter()
            for y in ys:
                dist[app.floor_from_height(cal, y)] += 1
            print('   仅按高度判定分布：', dict(dist))


if __name__ == '__main__':
    main()
