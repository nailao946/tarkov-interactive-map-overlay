// 下载地图 SVG + 标记图标到 assets/
import fs from 'node:fs';
import path from 'node:path';

const BASE = 'https://www.eftarkov.com';
const ROOT = import.meta.dirname;
const DATA = path.join(ROOT, 'data');
const MAPS_DIR = path.join(ROOT, 'assets', 'maps');
const ICONS_DIR = path.join(ROOT, 'assets', 'icons');
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36';

fs.mkdirSync(MAPS_DIR, { recursive: true });
fs.mkdirSync(ICONS_DIR, { recursive: true });

async function dl(url, outPath) {
  if (fs.existsSync(outPath) && fs.statSync(outPath).size > 0) { return 'cached'; }
  for (let i = 0; i < 3; i++) {
    try {
      const res = await fetch(BASE + url, { headers: { 'User-Agent': UA } });
      if (!res.ok) { console.error('  HTTP', res.status, url); await new Promise(r=>setTimeout(r,500)); continue; }
      const buf = Buffer.from(await res.arrayBuffer());
      fs.mkdirSync(path.dirname(outPath), { recursive: true });
      fs.writeFileSync(outPath, buf);
      return 'ok';
    } catch (e) { console.error('  ERR', e.message, url); await new Promise(r=>setTimeout(r,500)); }
  }
  return 'fail';
}

async function main() {
  const mapFiles = fs.readdirSync(DATA).filter(f => /^map_[0-9a-f]{24}\.json$/.test(f));
  let svgCount = 0, iconCount = 0;
  const icons = new Set();

  for (const f of mapFiles) {
    const j = JSON.parse(fs.readFileSync(path.join(DATA, f), 'utf-8'));
    if (!j.config) continue;
    for (const floor of (j.config.floors || [])) {
      const src = floor.src;
      if (!src) continue;
      const outPath = path.join(MAPS_DIR, path.basename(src));
      // 同名可能冲突，用 mapId/floor 目录更稳妥
      const safePath = path.join(MAPS_DIR, j.id, path.basename(src));
      const r = await dl(src, safePath);
      if (r === 'ok') svgCount++;
      // 同时记录映射到数据里（改 src 为本地路径）
      floor.src_local = `/assets/maps/${j.id}/${path.basename(src)}`;
    }
    for (const mk of (j.config.markers || [])) {
      if (mk.icon && mk.icon.startsWith('/uploads/mapIcon/')) icons.add(mk.icon);
    }
    // 写回（更新 src_local）
    fs.writeFileSync(path.join(DATA, f), JSON.stringify(j, null, 2));
  }

  for (const ic of icons) {
    const outPath = path.join(ICONS_DIR, path.basename(ic));
    const r = await dl(ic, outPath);
    if (r === 'ok') iconCount++;
  }

  console.log('SVG downloaded:', svgCount);
  console.log('Icons downloaded:', iconCount, 'unique:', icons.size);
}
main().catch(e => { console.error(e); process.exit(1); });
