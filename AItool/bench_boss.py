# -*- coding: utf-8 -*-
"""BOSS 解析性能压测：造一份很长的战局日志，测单次 poll（含重建）耗时。

用法：python AItool/bench_boss.py [行数]
"""
import os
import sys
import time
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'Project'))

import boss_monitor as bm  # noqa: E402


def build_log(lines, path):
    base = datetime.now() - timedelta(hours=2)
    ts = lambda s: (base + timedelta(seconds=s)).strftime('%Y-%m-%d %H:%M:%S.%f')
    log = []
    log.append('%s|1.3.5.1|Debug|application|MatchingCompleted:raid\n' % ts(0))
    log.append('%s|1.3.5.1|Debug|application|TRACE-NetworkGameCreate '
               'profileStatus:0 Location: bigmap RaidId:R1, Online:False Locations:bigmap\n' % ts(1))
    log.append('%s|1.3.5.1|Debug|application|GameStarted:R1\n' % ts(2))
    log.append('%s|1.3.5.1|Info|output|RealDateTime:12/01/2026 10:00:00  '
               'GameDateTime:12/01/2026 10:00:00  factor:7 debug:False\n' % ts(3))
    log.append('%s|1.3.5.1|Trace|aiData|Init Boss wave:bossBully ShallSpawn:True '
               'BossChance:30\n' % ts(4))
    log.append('%s|1.3.5.1|Trace|aiData|Bot activate role:bossBully '
               'pos:(10.0, 0.0, 10.0) profileId:p1 id:5\n' % ts(5))
    n = 0
    t = 6.0
    while n < lines:
        log.append('%s|1.3.5.1|Trace|aiData|Bot activate role:assault '
                   'pos:(%.1f, 0.0, %.1f) profileId:s%d id:%d\n'
                   % (ts(t), n * 0.01, n * 0.02, n, 1000 + n))
        n += 1
        t += 0.05
        if n % 500 == 0:
            log.append('%s|1.3.5.1|Trace|aiData|Init Boss wave:pmcUSEC '
                       'ShallSpawn:True BossChance:60\n' % ts(t))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(''.join(log))
    return len(log)


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 60000
    root = os.path.join(HERE, '_benchlogs')
    session = os.path.join(root, 'Logs', 'log_2026.12.01_10-00-00_bench')
    path = os.path.join(session, 'bench aiData_000.log')
    total = build_log(count, path)
    mb = os.path.getsize(path) / 1048576.0
    print('日志：%d 行 / %.1f MB' % (total, mb))

    mon = bm.BossMonitor({'bigmap': 'x'})
    t0 = time.perf_counter()
    rounds = 0
    while True:
        mon.poll(os.path.join(root, 'Logs'))
        rounds += 1
        if '载入' not in mon.diagnostic or rounds > 200:
            break
    load = time.perf_counter() - t0
    print('首次载入：%d 轮 %.2fs，事件 %d 条' % (rounds, load, len(mon._events)))

    t0 = time.perf_counter()
    for _ in range(3):
        mon._rebuild()
    rebuild = (time.perf_counter() - t0) / 3
    print('单次重建：%.1f ms' % (rebuild * 1000))

    s = mon.summary()
    print('首领判定：', [(b['role'], b['state']) for b in s['bosses']][:4])
    # 追加一行，测增量
    with open(path, 'a', encoding='utf-8') as f:
        f.write('%s|1.3.5.1|Trace|aiData|Bot activate role:assault pos:(1,2,3) '
                'profileId:tail id:99999\n' % datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f'))
    t0 = time.perf_counter()
    for _ in range(5):
        mon.poll(os.path.join(root, 'Logs'))
    print('增量 poll（5 次）：%.1f ms' % ((time.perf_counter() - t0) * 1000))
    import shutil
    shutil.rmtree(root, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
