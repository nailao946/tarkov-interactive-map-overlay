// 数据提取脚本：从 eftarkov.com 提取所有地图数据 + 校准参数 + 日志映射
// 运行：node extract.mjs
import fs from 'node:fs';
import path from 'node:path';

const BASE = 'https://www.eftarkov.com';
const ROOT = import.meta.dirname;
const PARENT = path.dirname(ROOT);
const DATA = path.join(ROOT, 'data');

const UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36';

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

async function fetchText(url, retries = 3) {
  for (let i = 0; i < retries; i++) {
    try {
      const res = await fetch(url, { headers: { 'User-Agent': UA, 'Accept': 'text/html,*/*' } });
      if (res.ok) return await res.text();
      console.error('  HTTP', res.status, url);
    } catch (e) { console.error('  ERR', e.message, url); }
    await sleep(800 * (i + 1));
  }
  return null;
}

// 字符串感知的花括号匹配：从 start 的 '{' 开始找到匹配的 '}'
function matchBraces(text, start) {
  let depth = 0, inStr = false, quote = '', inLine = false, inBlock = false;
  for (let k = start; k < text.length; k++) {
    const c = text[k];
    if (inLine) { if (c === '\n') inLine = false; continue; }
    if (inBlock) { if (c === '*' && text[k + 1] === '/') { inBlock = false; k++; } continue; }
    if (inStr) {
      if (c === '\\') { k++; continue; }
      if (c === quote) inStr = false;
      continue;
    }
    if (c === '/' && text[k + 1] === '/') { inLine = true; continue; }
    if (c === '/' && text[k + 1] === '*') { inBlock = true; k++; continue; }
    if (c === '"' || c === "'") { inStr = true; quote = c; continue; }
    if (c === '{') depth++;
    else if (c === '}') { depth--; if (depth === 0) return k + 1; }
  }
  return -1;
}

function extractObject(js, declName) {
  const i = js.indexOf(declName);
  if (i < 0) return null;
  const start = js.indexOf('{', i);
  if (start < 0) return null;
  const end = matchBraces(js, start);
  if (end < 0) return null;
  const body = js.slice(start, end);
  try {
    // eslint-disable-next-line no-eval
    return eval('(' + body + ')');
  } catch (e) {
    console.error('eval failed for', declName, e.message);
    return null;
  }
}

async function main() {
  fs.mkdirSync(DATA, { recursive: true });

  // ---------- 1. 从 interactive-map.js 提取 ----------
  const jsPath = path.join(path.dirname(ROOT), 'interactive-map.js');
  if (!fs.existsSync(jsPath)) { console.error('interactive-map.js 不存在'); process.exit(1); }
  const js = fs.readFileSync(jsPath, 'utf-8');

  const locatorConfigs = extractObject(js, 'const locatorConfigs = {');
  const logTargets = extractObject(js, 'const AUTO_MAP_LOG_TARGETS = {');
  const logLabels = extractObject(js, 'const AUTO_MAP_LOG_LABELS = {');
  console.log('locatorConfigs maps:', locatorConfigs ? Object.keys(locatorConfigs).length : 0);
  console.log('logTargets:', logTargets ? Object.keys(logTargets).length : 0);

  fs.writeFileSync(path.join(DATA, 'locator_configs.json'), JSON.stringify(locatorConfigs || {}, null, 2));
  fs.writeFileSync(path.join(DATA, 'log_targets.json'), JSON.stringify(logTargets || {}, null, 2));
  fs.writeFileSync(path.join(DATA, 'log_labels.json'), JSON.stringify(logLabels || {}, null, 2));

  // ---------- 2. 从已有 HTML 提取地图列表 ----------
  const htmlPath = path.join(PARENT, 'map_page.html');
  const html = fs.readFileSync(htmlPath, 'utf-8');
  const mapList = [];
  const seen = new Set();
  const re = /href="\/map\/([0-9a-f]{24})"[^>]*>([^<]+)<\/a>/g;
  let m;
  while ((m = re.exec(html)) !== null) {
    const id = m[1], name = m[2].trim();
    if (!seen.has(id)) { seen.add(id); mapList.push({ id, name }); }
  }
  console.log('map list:', mapList.length, mapList.map(x => x.name).join(','));
  fs.writeFileSync(path.join(DATA, 'maps.json'), JSON.stringify(mapList, null, 2));

  // ---------- 3. 抓取每张地图页，提取 map-config + 任务 ----------
  const allMaps = {};
  for (const map of mapList) {
    console.log('fetching map:', map.name, map.id);
    const pageHtml = await fetchText(`${BASE}/map/${map.id}`);
    if (!pageHtml) { console.error('  skip', map.name); continue; }
    const cm = pageHtml.match(/<script id="map-config"[^>]*>([\s\S]*?)<\/script>/);
    let config = null;
    if (cm) {
      try { config = JSON.parse(cm[1]); } catch (e) { console.error('  config parse err', map.name, e.message); }
    }
    const tasks = extractTasks(pageHtml);
    allMaps[map.id] = {
      id: map.id,
      name: map.name,
      config: config,
      tasks: tasks
    };
    fs.writeFileSync(path.join(DATA, `map_${map.id}.json`), JSON.stringify({ id: map.id, name: map.name, config, tasks }, null, 2));
    await sleep(400);
  }
  console.log('done. maps extracted:', Object.keys(allMaps).length);
}

// 从地图页 HTML 提取任务/剧情列表
function extractTasks(html) {
  const tasks = [];
  // 定位所有任务行起始位置
  const starts = [];
  const rowStartRe = /<div class="map-task-row[^"]*"/g;
  let sm;
  while ((sm = rowStartRe.exec(html)) !== null) starts.push(sm.index);

  for (let i = 0; i < starts.length; i++) {
    const start = starts[i];
    const end = (i + 1 < starts.length) ? starts[i + 1] : Math.min(start + 4000, html.length);
    const chunk = html.slice(start, end);

    const keyM = chunk.match(/data-(?:task-row|story-row)="([^"]+)"/);
    if (!keyM) continue;
    const id = keyM[1];
    const isStory = /^unlock:/.test(id) || chunk.includes('map-story-row');

    const titleM = chunk.match(/map-task-titleline">\s*<span>([^<]+)<\/span>/);
    const smallM = chunk.match(/<\/span>\s*(?:<\/span>)?\s*<small>([^<]+)<\/small>/);
    const detailM = chunk.match(/class="map-task-detail" href="([^"]+)"/);

    // 楼层按钮（每个 data-floor）
    const floors = [];
    const floorRe = /data-(?:task|story)(?:-floor)?="[^"]*"\s+data-floor="([^"]+)">([^<]+)<\/button>/g;
    let fm;
    while ((fm = floorRe.exec(chunk)) !== null) {
      const f = fm[1];
      if (!floors.some(x => x.floor === f)) floors.push({ floor: f, label: fm[2].trim() });
    }

    // 目标文本：kill-objectives / requirements 里的文字
    const objectives = [];
    const objRe = /class="map-task-(?:kill-objectives|objectives)"[^>]*>([\s\S]*?)<\/div>/g;
    let om;
    while ((om = objRe.exec(chunk)) !== null) {
      const txt = om[1].replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ').trim();
      if (txt) objectives.push(txt);
    }

    tasks.push({
      id,
      isStory,
      title: titleM ? titleM[1].trim() : '',
      trader: smallM ? smallM[1].trim() : '',
      detail: detailM ? detailM[1] : '',
      objectives,
      floors
    });
  }
  return tasks;
}

main().catch(e => { console.error(e); process.exit(1); });
