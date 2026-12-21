# -*- coding: utf-8 -*-
"""Download item icons used by loot_points.json and attach local icon paths."""
import json
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data', 'loot_points.json')
ICON_DIR = os.path.join(ROOT, 'assets', 'loot_icons')
ITEMS_URL = 'https://tarkov-helper.cn/api/sync/collection/items?lang=zh&mode=common'
HEADERS = {'User-Agent': 'Mozilla/5.0'}


def fetch_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=180) as r:
        return json.load(r)


def main():
    data = json.load(open(DATA, encoding='utf-8'))
    ids = set()
    for m in data['maps'].values():
        for it in m.get('looseItems') or []:
            ids.add(str(it.get('id')))
    items = fetch_json(ITEMS_URL)['data']['items_zh']
    info = {str(it.get('id')): it for it in items if it.get('id')}
    os.makedirs(ICON_DIR, exist_ok=True)

    jobs = []
    for iid in ids:
        it = info.get(iid) or {}
        url = it.get('cdnIconLink') or it.get('cdnGridImageLink') or ''
        if not url:
            continue
        ext = os.path.splitext(url.split('?')[0])[1].lower()
        if ext not in ('.webp', '.png', '.jpg', '.jpeg'):
            ext = '.webp'
        dest = os.path.join(ICON_DIR, iid + ext)
        if os.path.exists(dest) and os.path.getsize(dest) > 0:
            continue
        jobs.append((url, dest))

    def download(job):
        url, dest = job
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as r:
                blob = r.read()
            if blob:
                with open(dest, 'wb') as f:
                    f.write(blob)
                return True
        except Exception as e:
            print('FAIL', os.path.basename(dest), str(e)[:80])
        return False

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(download, jobs))
    print('downloaded', sum(1 for x in results if x), '/', len(jobs))

    for m in data['maps'].values():
        for it in m.get('looseItems') or []:
            iid = str(it.get('id'))
            it['icon'] = ''
            for ext in ('.webp', '.png', '.jpg', '.jpeg'):
                rel = '/assets/loot_icons/' + iid + ext
                if os.path.exists(os.path.join(ICON_DIR, iid + ext)):
                    it['icon'] = rel
                    break
    with open(DATA, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    print('icon files', len([f for f in os.listdir(ICON_DIR) if os.path.isfile(os.path.join(ICON_DIR, f))]))
    print('data MB', round(os.path.getsize(DATA) / 1048576, 2))


if __name__ == '__main__':
    main()
