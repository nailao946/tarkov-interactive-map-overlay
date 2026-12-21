# -*- coding: utf-8 -*-
"""把真实日志截断到某一时刻之前，做成“还在战局中”的快照，方便离线验证 UI。

用法：python AItool/snapshot_logs.py "2026-12-01 13:17:00" [输出目录]
"""
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = r'D:\Game\TKF\Escape from Tarkov\Logs'


def newest(log_dir):
    pat = re.compile(r'^log_(\d{4}\.\d{2}\.\d{2}_\d{1,2}-\d{2}-\d{2})_')
    dirs = [d for d in os.listdir(log_dir)
            if os.path.isdir(os.path.join(log_dir, d)) and pat.match(d)]
    return os.path.join(log_dir, max(dirs, key=lambda d: pat.match(d).group(1)))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    cut = sys.argv[1]
    out_root = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, '_pointlogs')
    src = newest(SRC)
    dst = os.path.join(out_root, 'Logs', os.path.basename(src))
    shutil.rmtree(out_root, ignore_errors=True)
    os.makedirs(dst)
    ts = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})')
    for name in os.listdir(src):
        if not name.endswith('.log'):
            continue
        kept = []
        with open(os.path.join(src, name), 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                m = ts.match(line)
                if m and m.group(1) > cut:
                    continue
                kept.append(line)
        with open(os.path.join(dst, name), 'w', encoding='utf-8') as f:
            f.write(''.join(kept))
    print('快照输出：', os.path.join(out_root, 'Logs'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
