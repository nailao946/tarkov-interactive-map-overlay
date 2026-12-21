// 抓取 boss 刷新率/装备数据 → data/boss_data.json
import fs from 'node:fs';
import path from 'node:path';

const BASE = 'https://www.eftarkov.com';
const ROOT = import.meta.dirname;
const DATA = path.join(ROOT, 'data');
const BOSS_DIR = path.join(ROOT, 'assets', 'boss');
const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36';

fs.mkdirSync(BOSS_DIR, { recursive: true });

async function fetchText(url, retries = 3) {
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(url, { headers: { 'User-Agent': UA } });
      if (res.ok) return await res.text();
      console.error('  HTTP', res.status, url);
    } catch (e) { console.error('  ERR', e.message, url); }
    await new Promise(r => setTimeout(r, 800 * (i + 1)));
  }
  return null;
}

async function dl(url, outPath) {
  if (fs.existsSync(outPath) && fs.statSync(outPath).size > 0) return;
  try {
    const res = await fetch(BASE + url, { headers: { 'User-Agent': UA } });
    if (res.ok) {
      fs.writeFileSync(outPath, Buffer.from(await res.arrayBuffer()));
    }
  } catch (e) {}
}

// 从地图数据收集 boss_id
function collectBossIds() {
  const ids = new Set();
  for (const f of fs.readdirSync(DATA)) {
    if (!/^map_[0-9a-f]{24}\.json$/.test(f)) continue;
    const j = JSON.parse(fs.readFileSync(path.join(DATA, f), 'utf-8'));
    for (const mk of (j.config?.markers || [])) {
      if (mk.boss_id) ids.add(mk.boss_id);
    }
  }
  return [...ids];
}

function parseBossPage(id, html) {
  const name = (html.match(/<h1 class="boss-title[^"]*">([^<]+)<\/h1>/) || [])[1] || id;
  const avatar = (html.match(/<img[^>]*src="(\/uploads\/boss\/[^"]+)"[^>]*alt="[^"]*"/) || [])[1] || '';

  // 刷新区块
  const spawns = [];
  const spawnCardRe = /boss-spawn-card">([\s\S]*?)(?=boss-spawn-card"|boss-spawn-grid|<\/section>)/g;
  let sm;
  while ((sm = spawnCardRe.exec(html)) !== null) {
    const chunk = sm[1];
    const mapName = (chunk.match(/boss-spawn-map-link"[^>]*>([^<]+)<\/a>/) || [])[1];
    const mapId = (chunk.match(/href="\/map\/([0-9a-f]{24})/) || [])[1];
    const rate = (chunk.match(/boss-spawn-rate"[^>]*title="[^"]*?([\d.]+%)/) || [])[1]
      || (chunk.match(/boss-spawn-rate"[^>]*>([\d.]+%)</) || [])[1];
    const areas = (chunk.match(/boss-spawn-meta-value">([^<]+)<\/div>/) || [])[1];
    if (mapName || rate) spawns.push({ map: (mapName || '').trim(), map_id: mapId || '', rate: rate || '', areas: (areas || '').trim() });
  }

  // 装备
  const equipment = [];
  const itemRe = /boss-item-card"[^>]*href="\/item\/([0-9a-f]+)"[\s\S]*?src="(\/uploads\/base\/[^"]+)"[\s\S]*?boss-item-name">([^<]+)<\/div>/g;
  let im;
  while ((im = itemRe.exec(html)) !== null) {
    equipment.push({ id: im[1], name: im[3].trim(), image: im[2] });
  }

  // 武器 + 弹药
  const firearms = [];
  const firearmRe = /boss-firearm-card">([\s\S]*?)(?=boss-firearm-card"|boss-section|<\/section>)/g;
  let fm;
  while ((fm = firearmRe.exec(html)) !== null) {
    const c = fm[1];
    const fid = (c.match(/href="\/item\/([0-9a-f]+)"/) || [])[1];
    const fname = (c.match(/boss-firearm-name">([^<]+)<\/div>/) || [])[1];
    const fimg = (c.match(/boss-firearm-main[^>]*>[\s\S]*?src="(\/uploads\/base\/[^"]+)"/) || [])[1]
      || (c.match(/src="(\/uploads\/base\/[^"]+)"/) || [])[1];
    const ammo = [];
    const ammoRe = /boss-ammo-chip"[^>]*href="\/item\/([0-9a-f]+)"[\s\S]*?src="(\/uploads\/base\/[^"]+)"[\s\S]*?<span>([^<]+)<\/span>/g;
    let am;
    while ((am = ammoRe.exec(c)) !== null) {
      ammo.push({ id: am[1], name: am[3].trim(), image: am[2] });
    }
    if (fname) firearms.push({ id: fid || '', name: fname.trim(), image: fimg || '', ammo });
  }

  return { id, name: name.trim(), avatar, spawns, equipment, firearms };
}

async function main() {
  const ids = collectBossIds();
  console.log('boss ids:', ids.length);
  const result = {};
  for (const id of ids) {
    console.log('fetch boss', id);
    const html = await fetchText(`${BASE}/boss/${id}`);
    if (!html) { console.error('  skip', id); continue; }
    const b = parseBossPage(id, html);
    result[id] = b;
    // 下载头像
    if (b.avatar) await dl(b.avatar, path.join(BOSS_DIR, path.basename(b.avatar)));
    await new Promise(r => setTimeout(r, 300));
  }
  fs.writeFileSync(path.join(DATA, 'boss_data.json'), JSON.stringify(result, null, 2));
  console.log('done. bosses:', Object.keys(result).length);
  // 预览
  for (const [k, v] of Object.entries(result)) {
    console.log(`  ${v.name}: rate=${(v.spawns[0]||{}).rate || '?'} spawns=${v.spawns.length} equip=${v.equipment.length} guns=${v.firearms.length}`);
  }
}
main().catch(e => { console.error(e); process.exit(1); });
