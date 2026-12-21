"""把 assets/maps/<map>/<floor>.svg（矢量）重新栅格化成小地图用的高分辨率 PNG。

原来的 maps_png 只有配置尺寸的 0.5~0.7 倍，小地图一放大就糊；这里用 Edge 无头模式
按 ~300 万像素重新渲染（约 1.0~1.9 倍配置尺寸），小地图按源图裁切后单次重采样，
放大到 8 倍也不糊。

用法：
  python AItool/rasterize_maps.py              # 全部重做
  python AItool/rasterize_maps.py --only 5714dc692459777137212e12
  python AItool/rasterize_maps.py --check      # 只报告尺寸，不渲染
"""
import glob
import json
import os
import subprocess
import sys
import tempfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.join(os.path.dirname(HERE), 'Project')
DATA = os.path.join(PROJ, 'data')
ASSETS = os.path.join(PROJ, 'assets')
OUT = os.path.join(ASSETS, 'maps_png')
TG = os.path.join(os.path.dirname(HERE), 'AItool', '_raster_tmp')

# 小地图窗口 320px、主地图最大 8 倍缩放 → 源图最长边 2400 就足够（8 倍时约 1:1）
TARGET_SIDE = 2400        # 目标最长边像素
PIXEL_CAP = 3_200_000     # 单层像素上限（RGBA 约 12.8MB 内存）
MAX_SCALE = 2.0
MIN_SCALE = 0.35

EDGE_CANDIDATES = [
    r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
    r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
]

HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;background:transparent;overflow:hidden;}}
img{{display:block;width:{w}px;height:{h}px;}}
</style></head><body><img src="file:///{src}"></body></html>
"""


def find_edge():
    for p in EDGE_CANDIDATES:
        if os.path.exists(p):
            return p
    raise SystemExit('找不到 msedge.exe')


def target_scale(w, h):
    by_side = TARGET_SIDE / max(w, h)
    by_area = (float(PIXEL_CAP) / float(w * h)) ** 0.5
    return max(MIN_SCALE, min(MAX_SCALE, by_side, by_area))


def render(edge, svg, out_png, tw, th):
    os.makedirs(TG, exist_ok=True)
    page = os.path.join(TG, 'page.html')
    with open(page, 'w', encoding='utf-8') as f:
        f.write(HTML.format(w=tw, h=th, src=svg.replace('\\', '/')))
    prof = os.path.join(TG, 'prof')
    args = [edge, '--headless=new', '--disable-gpu', '--hide-scrollbars',
            '--force-device-scale-factor=1', '--default-background-color=00000000',
            '--window-size=%d,%d' % (tw, th), '--virtual-time-budget=6000',
            '--screenshot=' + out_png, '--user-data-dir=' + prof,
            '--no-first-run', '--allow-file-access-from-files',
            'file:///' + page.replace('\\', '/')]
    res = subprocess.run(args, capture_output=True, text=True, errors='replace')
    if not os.path.exists(out_png):
        raise RuntimeError('渲染失败: %s %s' % (svg, (res.stderr or '')[-200:]))


def main():
    only = None
    check = False
    argv = sys.argv[1:]
    if '--only' in argv:
        only = argv[argv.index('--only') + 1]
    if '--check' in argv:
        check = True
    edge = None if check else find_edge()
    total = 0
    for mp in sorted(glob.glob(os.path.join(DATA, 'map_*.json'))):
        d = json.load(open(mp, encoding='utf-8'))
        mid = d.get('id') or os.path.basename(mp)[4:-5]
        if only and mid != only:
            continue
        cfg = d.get('config') or {}
        for fl in (cfg.get('floors') or []):
            key = str(fl.get('key'))
            w, h = float(fl.get('width')), float(fl.get('height'))
            svg = os.path.join(ASSETS, 'maps', mid, '%s.svg' % key)
            if not os.path.exists(svg):
                print('  跳过（无 svg）：%s %s' % (mid, key))
                continue
            scale = target_scale(w, h)
            tw, th = int(round(w * scale)), int(round(h * scale))
            out_png = os.path.join(OUT, mid, '%s.png' % key)
            old = ''
            if os.path.exists(out_png):
                try:
                    old = ' 旧 %dx%d' % Image.open(out_png).size
                except Exception:
                    old = ''
            print('%-8s %-24s %-10s -> %dx%d (%.2fx)%s' %
                  (d.get('name') or '', mid, key, tw, th, scale, old))
            if check:
                continue
            os.makedirs(os.path.dirname(out_png), exist_ok=True)
            render(edge, svg, out_png, tw, th)
            im = Image.open(out_png)
            if im.size != (tw, th):
                raise SystemExit('尺寸不符：%s %s != %s' % (out_png, im.size, (tw, th)))
            total += os.path.getsize(out_png)
    if not check:
        print('\n合计 %.1f MB' % (total / 1048576.0))


if __name__ == '__main__':
    main()
