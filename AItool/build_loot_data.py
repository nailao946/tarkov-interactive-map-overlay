# -*- coding: utf-8 -*-
"""Build compact local loot data from tarkov-helper.cn public sync endpoints.

World coordinates are converted with the same locator calibration used by the
map and player marker, so loot points stay aligned with the existing SVGs.
"""
import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
import app

HEADERS = {'User-Agent': 'Mozilla/5.0'}
MAPS_URL = 'https://tarkov-helper.cn/api/sync/collection/maps?lang=zh&mode=pvp'
ITEMS_URL = 'https://tarkov-helper.cn/api/sync/collection/items?lang=zh&mode=common'


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=180) as resp:
        return json.load(resp)


def main():
    source = fetch(MAPS_URL)['data']['maps_zh']
    items_src = fetch(ITEMS_URL)['data']['items_zh']
    item_names = {}
    for it in items_src:
        iid = str(it.get('id') or '')
        if iid:
            item_names[iid] = {
                'name': it.get('name') or it.get('shortName') or iid,
                'shortName': it.get('shortName') or it.get('name') or iid,
            }

    our_maps = json.load(open(os.path.join(ROOT, 'data', 'maps.json'), encoding='utf-8'))
    if not isinstance(our_maps, list):
        our_maps = list(our_maps.values())
    by_id = {}
    for m in source:
        by_id.setdefault(str(m.get('id')), []).append(m)

    out = {'source': 'https://tarkov-helper.cn/maps', 'maps': {}}
    for om in our_maps:
        map_id = str(om['id'])
        cal = app.LOCATOR_CONFIGS.get(map_id)
        candidates = by_id.get(map_id, [])
        if not cal or not candidates:
            continue
        src = max(candidates, key=lambda m: len(m.get('lootContainers') or []) + len(m.get('lootLoose') or []))
        containers, loose, ctypes, loose_counts = [], [], {}, {}
        for c in (src.get('lootContainers') or []):
            pos = c.get('position') or {}
            pt = app.world_point_to_map(cal, pos.get('x'), pos.get('z'))
            if not pt:
                continue
            try:
                floor = app.floor_from_height(cal, pos.get('y'), pos.get('x'), pos.get('z'))
            except Exception:
                floor = str(cal.get('fallbackFloor') or '1')
            key = str(c.get('normalizedName') or c.get('lootContainer') or c.get('name') or 'container')
            name = c.get('name') or key
            containers.append({'x': round(pt['x'], 3), 'y': round(pt['y'], 3),
                               'floor': str(floor), 'type': key, 'name': name})
            t = ctypes.setdefault(key, {'key': key, 'name': name, 'count': 0})
            t['count'] += 1
        for p in (src.get('lootLoose') or []):
            pos = p.get('position') or {}
            pt = app.world_point_to_map(cal, pos.get('x'), pos.get('z'))
            if not pt:
                continue
            try:
                floor = app.floor_from_height(cal, pos.get('y'), pos.get('x'), pos.get('z'))
            except Exception:
                floor = str(cal.get('fallbackFloor') or '1')
            ids = list(dict.fromkeys(str(i) for i in (p.get('items') or []) if str(i) in item_names))
            if not ids:
                continue
            loose.append({'x': round(pt['x'], 3), 'y': round(pt['y'], 3),
                          'floor': str(floor), 'items': ids})
            for iid in ids:
                loose_counts[iid] = loose_counts.get(iid, 0) + 1
        if not containers and not loose:
            continue
        loose_items = []
        for iid, count in loose_counts.items():
            info = item_names.get(iid, {'name': iid, 'shortName': iid})
            loose_items.append({'id': iid, 'name': info['name'],
                                'shortName': info['shortName'], 'count': count})
        loose_items.sort(key=lambda x: (-x['count'], x['name']))
        out['maps'][map_id] = {
            'name': om.get('name') or src.get('name'),
            'containers': containers,
            'loose': loose,
            'containerTypes': sorted(ctypes.values(), key=lambda x: (-x['count'], x['name'])),
            'looseItems': loose_items,
        }
        print('%s: %d containers, %d loose, %d types, %d items' % (
            om.get('name'), len(containers), len(loose), len(ctypes), len(loose_items)))

    path = os.path.join(ROOT, 'data', 'loot_points.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print('written', path, round(os.path.getsize(path) / 1048576, 2), 'MB')


if __name__ == '__main__':
    main()
