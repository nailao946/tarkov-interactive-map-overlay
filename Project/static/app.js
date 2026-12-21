/* 塔科夫本地地图定位工具 - 前端 */
'use strict';

const SITE = 'https://www.eftarkov.com';
const $ = (sel) => document.querySelector(sel);
const COMPLETED_KEY = 'tarkov-completed-tasks';
const TARGETS_KEY = 'tarkov-selected-task-targets';
const ACCEPTED_KEY = 'tarkov-accepted-tasks';
const LOOT_SELECTION_KEY = 'tarkov-loot-selection-v1';
const CONTAINER_GLYPHS = {
  'bank-cash-register': '🏧', 'cash-register': '🧾', 'bank-safe': '🔐', 'safe': '🔐',
  'buried-barrel-cache': '🛢️', 'ground-cache': '📦', 'shturmans-stash': '🗃️',
  'civilian-body': '🧍', 'dead-scav': '☠️', 'pmc-body': '☠️', 'scav-body': '☠️',
  'lab-technician-body': '🧑‍🔬', 'drawer': '🗄️', 'duffle-bag': '🎒', 'jacket': '🧥',
  'grenade-box': '🧨', 'medbag': '🩹', 'medcase': '💊', 'medical-supply-crate': '🏥',
  'pc-block': '💻', 'plastic-suitcase': '🧳', 'ration-supply-crate': '🥫',
  'technical-supply-crate': '🔧', 'toolbox': '🧰', 'weapon-box': '🔫',
  'wooden-ammo-box': '📦', 'wooden-crate': '📦',
};
const MAP_FILTERS_KEY = 'tarkov-map-filters-v1';

const state = {
  maps: [], mapId: null, mapData: null, locator: null, locatorConfigs: {},
  floor: null, floorOrder: [], floors: {}, markers: [], categories: [],
  categoryById: {}, tasks: [], taskTitles: {},
  filters: {}, showObjectives: false, showMarkerNames: false,
  scale: 1, x: 0, y: 0, minScale: 0.05,
  player: null, cfg: {},
  dragging: false, lastX: 0, lastY: 0,
  autoFloor: true, autoMap: true,
  // 自动换层开启时，手动点其它楼层只做“临时查看”：
  // 记录手动层 + 当时玩家所在层，玩家上下楼后自动恢复跟随。
  manualFloor: null, manualFromPlayer: null,
  completed: loadCompleted(),
  accepted: loadAccepted(),
  selectedTargets: loadSelectedTargets(),
  lootData: null, lootTab: 'containers',
  lootSelections: loadLootSelections(),
  calibMsg: '', calibAt: 0,
  floorCalib: { samples: 0, offset: null },
};

function loadCompleted() {
  try { return JSON.parse(localStorage.getItem(COMPLETED_KEY) || '{}'); }
  catch (e) { return {}; }
}
function saveCompleted() {
  try { localStorage.setItem(COMPLETED_KEY, JSON.stringify(state.completed)); } catch (e) {}
}
function loadAccepted() {
  try { return JSON.parse(localStorage.getItem(ACCEPTED_KEY) || '{}'); }
  catch (e) { return {}; }
}
function saveAccepted() {
  try { localStorage.setItem(ACCEPTED_KEY, JSON.stringify(state.accepted)); } catch (e) {}
}
function loadLootSelections() {
  try {
    const obj = JSON.parse(localStorage.getItem(LOOT_SELECTION_KEY) || '{}');
    return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {};
  } catch (e) { return {}; }
}
function lootSelection() {
  if (!state.lootSelections[state.mapId]) {
    state.lootSelections[state.mapId] = { containers: [], loose: [] };
  }
  const sel = state.lootSelections[state.mapId];
  if (!Array.isArray(sel.containers)) sel.containers = [];
  if (!Array.isArray(sel.loose)) sel.loose = [];
  return sel;
}
function saveLootSelection() {
  try { localStorage.setItem(LOOT_SELECTION_KEY, JSON.stringify(state.lootSelections)); } catch (e) {}
}
function loadSelectedTargets() {
  try {
    const arr = JSON.parse(localStorage.getItem(TARGETS_KEY) || '[]');
    return Array.isArray(arr) ? arr.filter(x => typeof x === 'string') : [];
  } catch (e) { return []; }
}
function saveSelectedTargets() {
  try { localStorage.setItem(TARGETS_KEY, JSON.stringify(state.selectedTargets)); } catch (e) {}
}

/* 分类筛选：首次默认只开撤离点里的 PMC 与转移点，之后按地图记住用户选择。 */
function loadFilterMemory() {
  try {
    const obj = JSON.parse(localStorage.getItem(MAP_FILTERS_KEY) || '{}');
    return obj && typeof obj === 'object' && !Array.isArray(obj) ? obj : {};
  } catch (e) { return {}; }
}
function defaultFilterState(cfg) {
  const out = {};
  const categories = cfg.categories || [];
  categories.forEach(c => { out[c.id] = false; });
  const catById = {};
  categories.forEach(c => { catById[c.id] = c; });
  const rootName = (c) => {
    let cur = c;
    const seen = new Set();
    while (cur && cur.parent_id && catById[cur.parent_id] && !seen.has(cur.id)) {
      seen.add(cur.id);
      cur = catById[cur.parent_id];
    }
    return cur ? String(cur.name || '') : '';
  };
  (cfg.markers || []).forEach(m => {
    const path = String(m.category_path || '').trim();
    const cat = catById[m.category_id];
    const byPath = path === '撤离点 - PMC' || path === '撤离点 - 转移点';
    const byTree = cat && rootName(cat) === '撤离点' &&
      (String(cat.name) === 'PMC' || String(cat.name) === '转移点');
    // 狙击手默认打开：它是固定威胁，属于“随时都想知道在哪”的一类
    if (byPath || byTree || isNoFloorMarker(m)) out[m.category_id] = true;
  });
  return out;
}
function filtersForMap(mapId, cfg) {
  const defaults = defaultFilterState(cfg);
  const saved = loadFilterMemory()[mapId];
  if (!saved || typeof saved !== 'object') return defaults;
  const out = { ...defaults };
  Object.keys(out).forEach(catId => {
    if (catId in saved) out[catId] = saved[catId] !== false;
    else out[catId] = false;  // 上次记忆中未启用的分类保持关闭
  });
  return out;
}
function saveCurrentFilters() {
  try {
    const memory = loadFilterMemory();
    memory[state.mapId] = { ...state.filters };
    localStorage.setItem(MAP_FILTERS_KEY, JSON.stringify(memory));
  } catch (e) {}
}

/* ---------------- API ---------------- */
async function api(path, opts) {
  const r = await fetch(path, opts);
  return r.json();
}

/* ---------------- 初始化 ---------------- */
async function init() {
  bindUI();
  const maps = await api('/api/maps');
  state.maps = maps;
  const lc = await api('/data/locator_configs.json');
  state.locatorConfigs = lc || {};
  try { state.lootData = await api('/data/loot_points.json'); } catch (e) { state.lootData = null; }
  renderMapSelect();
  const st = await api('/api/state');
  applyState(st);
  let initMap = st.current_map || maps[0].id;
  await selectMap(initMap);
  loadSettings(st.config);
  pollLoop();
  setInterval(pollLoop, 900);
  // 调试入口：地址栏加 #boss=<boss_id> 可直接打开该首领详情（方便核对刷新状态）
  if (location.hash.indexOf('#boss=') === 0) {
    setTimeout(() => openBossById(location.hash.slice(6)), 1200);
  }
  // 调试入口：地址栏加 #floor=2 可强制查看某一层（方便截图核对）
  const floorHash = /#floor=([^&]+)/.exec(location.hash);
  if (floorHash) {
    setTimeout(() => {
      const f = decodeURIComponent(floorHash[1]);
      if (state.floors[f]) { state.manualFloor = f; setFloor(f); }
    }, 1200);
  }
}

async function openBossById(bossId) {
  try {
    const b = await api('/api/boss/' + bossId);
    if (!b || !b.name) return;
    openPopup({ title: b.name, boss_id: bossId });
  } catch (e) { /* ignore */ }
}

async function pollLoop() {
  try {
    const st = await api('/api/state');
    applyState(st);
  } catch (e) { /* ignore */ }
}

function applyState(st) {
  state.cfg = st.config || {};
  state.autoFloor = !!state.cfg.auto_floor;
  state.autoMap = !!state.cfg.auto_map_switch;
  state.player = st.player;
  state.floorCalib = st.floor_calib || { samples: 0, offset: null };
  if (st.current_map && st.current_map !== state.mapId) {
    selectMap(st.current_map);
  }
  $('#locate-status').textContent = st.locate_status || '—';
  $('#log-status').textContent = st.log_status || '—';
  // 小地图开关按钮显示当前开关状态，避免误触热键后不知道地图去哪了
  const bm = $('#btn-minimap');
  if (bm && st.minimap) {
    const on = !!st.minimap.visible;
    bm.textContent = on ? '🗺 小地图' : '🗺 小地图·关';
    bm.classList.toggle('is-off', !on);
    bm.title = on ? '点击隐藏悬浮小地图（Ctrl+Shift+M）' : '点击显示悬浮小地图（Ctrl+Shift+M）';
  }
  const tr = $('#tracking-toggle');
  if (tr && !!st.config.tracking !== tr.checked) tr.checked = !!st.config.tracking;
  const tl = $('#tracking-label');
  if (tl) {
    tl.textContent = st.config.tracking ? (st.in_raid ? '追踪·战局内' : '追踪·等待进图') : '追踪';
    tl.parentElement.title = st.config.tracking
      ? (st.in_raid ? '已在战局内，按设定间隔自动截图' : '追踪已开启，检测到进入战局后才开始截图')
      : '进入战局后自动截图追踪';
  }
  renderPlayer();
  state.boss = st.boss || null;
  renderBossStrip(st.boss);
  renderBossDots();
}

/* ---------------- BOSS 刷新状态 ---------------- */
// 绿色=已刷新（还有活着的），红色=计划刷新，灰色=未刷新/已清掉
const BOSS_LABEL = {
  spawned: '', cleared: '0', planned: '计划',
  not_planned: '无', unknown: '?',
};
const BOSS_COLOR = {
  spawned: '#22c55e', cleared: '#788494', planned: '#ef4444',
  not_planned: '#788494', unknown: '#5b6676', pmc: '#38bdf8',
};
let bossStripSig = '';

function bossChipState(b) {
  let s = b.state || 'unknown';
  if (s === 'spawned' && !(b.alive > 0) && (b.dead > 0)) s = 'cleared';
  return s;
}

function renderBossStrip(boss) {
  const el = $('#boss-strip');
  if (!el) return;
  if (!boss || boss.ok === false) {
    el.hidden = !(boss && boss.diagnostic);
    el.innerHTML = boss && boss.diagnostic
      ? `<span class="hint">首领刷新监听：${esc(boss.diagnostic)}</span>` : '';
    return;
  }
  const parent = {
    followerBigPipe: 'bossKnight', followerBirdEye: 'bossKnight',
    followerBully: 'bossBully', followerKojaniy: 'bossKojaniy',
    followerSanitar: 'bossSanitar', followerZryachiy: 'bossZryachiy',
    followerTagilla: 'bossTagilla',
  };
  const merged = new Map();
  if (boss.has_ai_data) (boss.bosses || []).forEach(b => {
    const role = b.role || '';
    if (role.indexOf('follower') === 0) {
      const t = merged.get(parent[role]);
      if (t) {
        t.alive += b.alive || 0;
        t.dead += b.dead || 0;
        if (bossChipState(b) === 'spawned' && bossChipState(t) !== 'spawned') {
          t.state = 'spawned';
        }
      }
      return;
    }
    merged.set(role, {
      role, name: b.short || b.name || role, state: bossChipState(b),
      alive: b.alive || 0, dead: b.dead || 0, zone: b.zone || '',
    });
  });
  const order = { spawned: 0, cleared: 1, planned: 2, unknown: 3, not_planned: 4 };
  const chips = [...merged.values()].sort((a, b) => (order[a.state] ?? 9) - (order[b.state] ?? 9));
  const pmc = boss.pmc || null;
  const sig = JSON.stringify([boss.in_raid, boss.raid_ended, boss.has_ai_data,
    boss.diagnostic, chips, pmc && pmc.total]);
  if (sig === bossStripSig) return;
  bossStripSig = sig;

  let html = '';
  if (boss.raid_ended && !boss.in_raid) {
    html = '<span class="hint">本局已结束 · 等待下一局开始记录</span>';
  } else if (!chips.length && !(pmc && pmc.total)) {
    if (!boss.in_raid) html = '<span class="hint">未在战局 · 进入战局后自动识别首领刷新</span>';
    else if (!boss.has_ai_data) html = '<span class="hint">未检测到 AI 详细日志</span>';
    else html = '<span class="hint">本图无可识别首领</span>';
  } else {
    html = chips.map(c => {
      const detail = c.state === 'spawned' || c.state === 'cleared'
        ? `存活 ${c.alive} · 击杀 ${c.dead}` : (c.zone ? `区域 ${c.zone}` : '');
      const label = BOSS_LABEL[c.state] || '';
      const showCount = c.state === 'spawned' || c.state === 'cleared';
      return `<span class="boss-chip s-${c.state}" title="${esc(detail)}">
        <span class="dot" style="background:${BOSS_COLOR[c.state] || BOSS_COLOR.unknown}"></span>
        <b>${esc(c.name)}</b>${showCount
          ? `<span class="num">${c.alive}</span>`
          : (label ? `<span class="st">${esc(label)}</span>` : '')}</span>`;
    }).join('');
    if (pmc) {
      const total = Number(pmc.total) || 0;
      const tip = `AI PMC · USEC ${pmc.usec || 0} · BEAR ${pmc.bear || 0}`
        + (pmc.planned && pmc.planned.length ? ` · 计划 ${pmc.planned.length} 波` : '');
      html += `<span class="boss-chip s-pmc${total ? '' : ' is-zero'}" title="${esc(tip)}">
        <span class="dot" style="background:${total ? BOSS_COLOR.pmc : BOSS_COLOR.unknown}"></span>
        <b>PMC</b><span class="num">${total}</span></span>`;
    }
  }
  // 没开 AI 详细日志时，无论在不在战局都要给出“一键开启”入口
  const traceOn = !!(boss.logging && boss.logging.ai_trace);
  if (!boss.has_ai_data && !traceOn) {
    html += `<span class="log-state warn">未开启 AI 详细日志
      <button class="link" id="btn-enable-ai">一键开启</button></span>`;
  } else if (!boss.has_ai_data) {
    html += '<span class="log-state">AI 详细日志已开启 · 进入战局后开始记录</span>';
  } else if (boss.in_raid) {
    html += `<span class="log-state">首领日志已连接${boss.ai_log_time ? ' · ' + esc(boss.ai_log_time) : ''}</span>`;
  } else {
    html += `<span class="log-state">${esc(boss.diagnostic || '')}</span>`;
  }
  el.innerHTML = html;
  el.hidden = false;
  const btn = $('#btn-enable-ai');
  if (btn) btn.onclick = enableAiLogging;
}

async function enableAiLogging() {
  try {
    const r = await api('/api/logging/enable', { method: 'POST' });
    if (r.ok) {
      alert('已开启 AI 详细日志（原文件已备份）。\n请完全退出游戏后重新进入，新的战局才会记录首领刷新。');
    } else {
      alert('开启失败：' + (r.message || '未知错误'));
    }
  } catch (e) {
    alert('开启失败：' + e);
  }
}

/* 地图上的首领刷新位置（红点） */
let bossDotSig = '';
function renderBossDots(force) {
  const layer = $('#marker-layer');
  if (!layer) return;
  const boss = state.boss || {};
  const floor = String(state.floor);
  const pts = (boss.boss_points || []).filter(p => String(p.floor) === floor);
  const sig = JSON.stringify([state.mapId, floor, !!boss.in_raid, pts]);
  if (!force && sig === bossDotSig) return;
  bossDotSig = sig;
  layer.querySelectorAll('.boss-dot').forEach(e => e.remove());
  if (!pts.length) return;
  const labelled = new Set();
  pts.forEach(p => {
    const el = document.createElement('div');
    el.className = 'marker boss-dot';
    el.dataset.x = p.x; el.dataset.y = p.y;
    el.style.left = (Number(p.x) * state.scale) + 'px';
    el.style.top = (Number(p.y) * state.scale) + 'px';
    el.title = `${p.name || p.short || 'BOSS'} · 刷新位置 · ${floorDisplay(p.floor)}`;
    const name = p.short || p.name || '';
    // 同一个首领刷了多处时只标一次名字，避免地图上糊成一团
    const showName = name && !labelled.has(name);
    if (showName) labelled.add(name);
    el.innerHTML = `<span class="boss-dot-core"></span>` +
      (showName ? `<span class="marker-name">${esc(name)}</span>` : '');
    el.onclick = (e) => {
      e.stopPropagation();
      if (p.boss_id) openBossById(p.boss_id);
    };
    layer.appendChild(el);
  });
}

/* ---------------- 地图选择 ---------------- */
function renderMapSelect() {
  const sel = $('#map-select');
  sel.innerHTML = state.maps.map(m => `<option value="${m.id}">${m.name}</option>`).join('');
  sel.onchange = () => selectMap(sel.value);
}

async function selectMap(id) {
  if (!id) return;
  state.mapId = id;
  $('#map-select').value = id;
  const data = await api('/api/map/' + id);
  if (!data || !data.config) return;
  state.mapData = data;
  state.locator = (state.locatorConfigs && state.locatorConfigs[id]) || null;

  const cfg = data.config;
  state.floors = {};
  state.floorOrder = [];
  cfg.floors.forEach(f => { state.floors[f.key] = f; state.floorOrder.push(f.key); });
  state.markers = cfg.markers || [];
  state.categories = cfg.categories || [];
  state.filters = filtersForMap(id, cfg);
  state.taskTitles = cfg.taskTitles || {};
  state.tasks = data.tasks || [];
  state.categoryById = {};
  state.categories.forEach(c => state.categoryById[c.id] = c);

  // 默认优先落在「1 层」：像灯塔/工厂这种有地下层的图，打开就显示地下室很奇怪
  let defFloor = state.floorOrder.find(k => String(k) === '1') ?? state.floorOrder[0];
  if (state.autoFloor && state.player && state.player.floor && state.floors[state.player.floor]) {
    defFloor = String(state.player.floor);
  } else if (!state.autoFloor && state.floor && state.floors[state.floor]) {
    defFloor = state.floor;
  }
  state.manualFloor = null;
  state.manualFromPlayer = null;
  setFloor(defFloor);

  renderFloors();
  renderFilters();
  renderTasks();
  renderLootPanel();
  fitMap();
  updateFloorUI();
  api('/api/map/select', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ map_id: id }) });
}

function setFloor(f, auto = false) {
  if (!state.floors[f]) return;
  const changed = String(state.floor) !== String(f);
  state.floor = f;
  document.querySelectorAll('.floor-tab').forEach(b => {
    const on = b.dataset.floor === String(f);
    b.classList.toggle('is-active', on);
    if (on && auto && changed) {
      b.classList.remove('flash');
      void b.offsetWidth;
      b.classList.add('flash');
    }
  });
  renderMarkers();
  applyTransform();
  updateFloorUI();
}

/* 楼层识别状态：让用户能直接看到“自动换层有没有生效、识别成了几层、依据是什么”。 */
const FLOOR_SOURCE_LABEL = {
  calib: '手动标定', band: '高度表', zone: '楼层区域',
  'priority-zone': '优先区域', sample: '采样点', 'zone-near': '就近归层',
  fallback: '默认楼层',
};

function updateFloorUI() {
  const toggle = $('#auto-floor-toggle');
  const wrap = $('#floor-auto-wrap');
  if (toggle) toggle.checked = !!state.autoFloor;
  if (wrap) wrap.classList.toggle('is-on', !!state.autoFloor);

  const hint = $('#floor-hint');
  if (!hint) return;
  // 校准后的临时提示优先显示几秒
  if (state.calibMsg && Date.now() - state.calibAt < 6000) {
    hint.innerHTML = `<span class="calib-msg">${esc(state.calibMsg)}</span>`;
    return;
  }
  state.calibMsg = '';
  const p = state.player;
  const pf = p && p.floor !== null && p.floor !== undefined ? String(p.floor) : null;
  const known = pf && state.floors[pf] ? state.floors[pf] : null;
  const fname = known ? (known.name || pf + '层') : (pf ? pf + '层' : '');
  const y = p && p.gameY !== undefined && p.gameY !== null ? Number(p.gameY) : null;
  const ytxt = y !== null && Number.isFinite(y) ? ` (高度 ${y.toFixed(1)})` : '';
  const src = p && p.floorFrom ? FLOOR_SOURCE_LABEL[p.floorFrom] || '' : '';
  const srctxt = src ? ` <span class="src">· 依据 ${esc(src)}</span>` : '';

  if (!state.autoFloor) {
    hint.innerHTML = '手动选择楼层 · 勾选“自动换层”后跟随定位' +
      '<br><span class="src">识别不对时：先点正确楼层，再点右上角“校准”</span>';
    return;
  }
  if (!p) {
    hint.innerHTML = '自动换层已开启 · 等待定位坐标';
    return;
  }
  if (!pf) {
    hint.innerHTML = '<span class="warn">已定位，但未识别出楼层</span>';
    return;
  }
  if (!known) {
    hint.innerHTML = `<span class="warn">识别到 ${esc(fname)}，当前地图没有该楼层</span>${esc(ytxt)}`;
    return;
  }
  const manual = state.manualFloor && String(state.manualFloor) !== String(pf);
  if (manual) {
    hint.innerHTML = `识别到 <b>${esc(fname)}</b>${esc(ytxt)}${srctxt}` +
      ` · 正在查看 ${esc(floorDisplay(state.floor))}` +
      '<br><span class="src">不对就点“校准”，把这栋楼的层高记下来</span>';
    return;
  }
  let tail = '';
  const calib = state.floorCalib || {};
  if (!calib.samples && p.floorFrom !== 'calib' && p.floorFrom !== 'zone' &&
      p.floorFrom !== 'priority-zone') {
    tail = '<br><span class="src">这层不对？点正确楼层，再点右上角“校准”，一次修好整张图</span>';
  }
  hint.innerHTML = `自动跟随中 · 识别到 <b>${esc(fname)}</b>${esc(ytxt)}${srctxt}${tail}`;
}

/* 把当前站立位置记为选中的楼层：一次标定，整栋楼按层高换算 */
async function calibrateFloor() {
  const btn = $('#floor-calib');
  if (!state.player) {
    state.calibMsg = '还没有定位坐标，先按一次截图键再校准';
    state.calibAt = Date.now();
    updateFloorUI();
    return;
  }
  const r = await api('/api/floor/calibrate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ map_id: state.mapId, floor: state.floor }),
  }).catch(() => null);
  if (!r || !r.ok) {
    state.calibMsg = (r && r.message) || '校准失败';
    state.calibAt = Date.now();
    updateFloorUI();
    return;
  }
  const name = floorDisplay(state.floor);
  const off = r.offset;
  state.calibMsg = `已记住：这个位置是 ${name}` +
    (off !== null && off !== undefined ? `（整图高度表已校正 ${off > 0 ? '+' : ''}${off.toFixed(2)}m）` : '') +
    ' · 同栋楼上下层会按层高自动换算';
  state.calibAt = Date.now();
  if (btn) {
    btn.classList.add('is-done');
    setTimeout(() => btn.classList.remove('is-done'), 1200);
  }
  updateFloorUI();
  pollLoop();
}

function renderFloors() {
  const wrap = $('#floor-tabs');
  const labels = { '-1': '地下1层', '0': '地面' };
  wrap.innerHTML = state.floorOrder.map(f => {
    const name = state.floors[f].name || labels[f] || (f + '层');
    return `<button class="floor-tab" data-floor="${f}">${name}</button>`;
  }).join('');
  wrap.querySelectorAll('.floor-tab').forEach(b => {
    b.classList.toggle('is-active', String(b.dataset.floor) === String(state.floor));
    b.onclick = () => {
      const f = String(b.dataset.floor);
      // 自动换层开启时，手动点层视为临时查看；点回玩家所在层则恢复跟随。
      if (state.autoFloor && state.player && state.player.floor !== undefined && state.player.floor !== null) {
        const pf = String(state.player.floor);
        if (f === pf) {
          state.manualFloor = null;
          state.manualFromPlayer = null;
        } else {
          state.manualFloor = f;
          state.manualFromPlayer = pf;
        }
      }
      setFloor(f);
    };
  });
  updateFloorUI();
}

/* ---------------- 筛选 ---------------- */
function renderFilters() {
  const wrap = $('#filter-list');
  const counts = {};
  state.markers.forEach(m => { counts[m.category_id] = (counts[m.category_id] || 0) + 1; });
  // 选择状态通常已由 filtersForMap 初始化；异常缺项也按关闭处理，绝不默认全开。
  state.categories.forEach(c => { if (counts[c.id] && !(c.id in state.filters)) state.filters[c.id] = false; });

  const top = state.categories.filter(c => !c.parent_id);
  const usedCatIds = new Set();
  let html = `<div class="filter-all-row"><button class="filter-all-btn" id="filter-all-toggle">全选 / 全不选</button></div>`;
  top.forEach(t => {
    const children = state.categories.filter(c => c.parent_id === t.id);
    const used = children.filter(c => counts[c.id]);
    if (!used.length) return;
    const allOn = used.every(c => state.filters[c.id] !== false);
    html += `<div class="filter-cat"><span>${t.name}</span><button class="filter-cat-toggle" data-parent="${t.id}">${allOn ? '全选' : '全不选'}</button></div>`;
    used.forEach(c => {
      usedCatIds.add(c.id);
      const icon = firstIconFor(c.id);
      const checked = state.filters[c.id] !== false;
      html += `<label class="chk"><input type="checkbox" data-cat="${c.id}" ${checked ? 'checked' : ''}><span class="f-icon">${icon}</span><span class="f-name">${c.name}</span><span class="cnt">${counts[c.id]}</span></label>`;
    });
  });
  wrap.innerHTML = html;
  wrap.querySelectorAll('input[data-cat]').forEach(inp => {
    inp.onchange = () => {
      state.filters[inp.dataset.cat] = inp.checked;
      saveCurrentFilters();
      renderMarkers();
    };
  });
  // 分类全选
  wrap.querySelectorAll('.filter-cat-toggle').forEach(btn => {
    btn.onclick = () => {
      const pid = btn.dataset.parent;
      const children = state.categories.filter(c => c.parent_id === pid);
      const allOn = children.every(c => state.filters[c.id] !== false);
      children.forEach(c => { state.filters[c.id] = !allOn; });
      saveCurrentFilters();
      renderFilters();
      renderMarkers();
    };
  });
  // 全选/全不选
  $('#filter-all-toggle').onclick = () => {
    const allOn = [...usedCatIds].every(id => state.filters[id] !== false);
    usedCatIds.forEach(id => { state.filters[id] = !allOn; });
    saveCurrentFilters();
    renderFilters();
    renderMarkers();
  };
}

function firstIconFor(catId) {
  const m = state.markers.find(m => m.category_id === catId && m.icon);
  return m ? `<img src="${m.icon}" alt="">` : '';
}

/* 狙击手这类标记不分楼层：站在一楼也要看到楼顶的狙击点 */
const NO_FLOOR_KEYWORDS = ['狙击', 'sniper', 'marksman', '射手'];
function isNoFloorMarker(mk) {
  const blob = `${mk.category_path || ''} ${mk.category || ''}`.toLowerCase();
  return NO_FLOOR_KEYWORDS.some(k => blob.indexOf(k) >= 0);
}

/* ---------------- 标记渲染（矢量清晰：改尺寸缩放，图标固定大小） ---------------- */
function renderMarkers() {
  const layer = $('#marker-layer');
  const f = state.floors[state.floor];
  if (!f) return;
  const W = Number(f.width), H = Number(f.height);
  const img = $('#map-img');
  img.src = f.src;
  layer.innerHTML = '';

  state.markers.forEach(mk => {
    const visible = state.filters[mk.category_id] !== false;
    const pin = isNoFloorMarker(mk);
    // 狙击手不跟楼层走：任何一层都按本层强度画出来（带琥珀色虚线环）
    const isOtherFloor = String(mk.floor_key) !== String(state.floor) && !pin;

    if (mk.marker_type === 'label') {
      if (isOtherFloor) return;
      const el = document.createElement('div');
      el.className = 'landmark-label';
      el.dataset.x = mk.x; el.dataset.y = mk.y;
      el.textContent = mk.title;
      layer.appendChild(el);
      return;
    }
    if (!visible) return;

    if (mk.marker_type === 'area' && Array.isArray(mk.area_points) && mk.area_points.length >= 3) {
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.classList.add('area-marker');
      const poly = document.createElementNS('http://www.w3.org/2000/svg', 'polygon');
      poly.setAttribute('points', mk.area_points.map(p => `${p.x},${p.y}`).join(' '));
      if (isOtherFloor) svg.style.opacity = '0.25';
      svg.appendChild(poly);
      layer.appendChild(svg);
    }

    const btn = document.createElement('button');
    btn.className = 'marker' + (isOtherFloor ? ' is-other-floor' : '') +
      (pin ? ' is-no-floor' : '');
    btn.dataset.x = mk.x; btn.dataset.y = mk.y;
    btn.style.color = mk.color || '#f59e0b';
    btn.title = pin ? `${mk.title}（不分楼层显示）` : mk.title;
    if (mk.icon) {
      const im = document.createElement('img');
      im.src = mk.icon;
      btn.appendChild(im);
    } else {
      btn.textContent = '●';
      btn.style.fontSize = '18px';
    }
    if (state.showMarkerNames && mk.title) {
      const nm = document.createElement('span');
      nm.className = 'marker-name';
      nm.textContent = mk.title;
      btn.appendChild(nm);
    }
    btn.onclick = (e) => { e.stopPropagation(); openPopup(mk); };
    layer.appendChild(btn);
  });

  renderLootMarkers(layer);
  renderBossDots(true);   // 图层被清空后要重新打点

  // 用户单独勾选的任务/剧情目标：不受分类筛选和普通标记显隐影响，
  // 用带编号的脉冲圈标在地图上；编号与右侧目标顺序一致。
  state.selectedTargets.forEach((targetId, order) => {
    const mk = state.markers.find(m => String(m.id) === String(targetId));
    if (!mk || String(mk.floor_key) !== String(state.floor)) return;
    const pin = document.createElement('button');
    pin.className = 'marker task-target-pin';
    pin.dataset.x = mk.x;
    pin.dataset.y = mk.y;
    pin.title = `已标记：${mk.title || '目标'}（在右侧再次点击可取消）`;
    if (mk.icon) {
      const im = document.createElement('img');
      im.src = mk.icon;
      pin.appendChild(im);
    } else {
      pin.textContent = '🎯';
    }
    const num = document.createElement('span');
    num.className = 'pin-index';
    num.textContent = String(order + 1);
    pin.appendChild(num);
    pin.onclick = (e) => { e.stopPropagation(); openPopup(mk); };
    layer.appendChild(pin);
  });
  applyTransform();
}

function renderLootMarkers(layer) {
  const data = lootMapData();
  if (!data) return;
  const sel = lootSelection();
  const floor = String(state.floor);
  const add = (p, kind, glyph, title, icon) => {
    const el = document.createElement('div');
    el.className = 'marker loot-marker ' + (kind === 'loose' ? 'loot-loose' : 'loot-container');
    el.dataset.x = p.x;
    el.dataset.y = p.y;
    el.title = title;
    if (icon) {
      const im = document.createElement('img');
      im.src = icon;
      el.appendChild(im);
    } else {
      const span = document.createElement('span');
      span.className = 'loot-glyph';
      span.textContent = glyph || '📦';
      el.appendChild(span);
    }
    layer.appendChild(el);
  };
  if (sel.containers.length) {
    const wanted = new Set(sel.containers);
    const names = {};
    (data.containerTypes || []).forEach(t => { names[t.key] = t.name; });
    (data.containers || []).forEach(p => {
      if (String(p.floor) !== floor || !wanted.has(p.type)) return;
      add(p, 'container', CONTAINER_GLYPHS[p.type] || '📦',
          `${p.name || names[p.type] || '容器'} · ${floorDisplay(p.floor)}`);
    });
  }
  if (sel.loose.length) {
    const wanted = new Set(sel.loose);
    const names = {}, icons = {};
    (data.looseItems || []).forEach(it => {
      names[it.id] = it.shortName || it.name;
      icons[it.id] = it.icon || '';
    });
    (data.loose || []).forEach(p => {
      if (String(p.floor) !== floor) return;
      const hits = (p.items || []).filter(id => wanted.has(id));
      if (!hits.length) return;
      add(p, 'loose', '◆', `${hits.map(id => names[id] || id).join(' / ')} · ${floorDisplay(p.floor)}`,
          icons[hits[0]] || '');
    });
  }
}

function applyTransform() {
  const f = state.floors[state.floor];
  if (!f) return;
  const W = Number(f.width), H = Number(f.height);
  const s = state.scale;
  $('#stage').style.left = state.x + 'px';
  $('#stage').style.top = state.y + 'px';
  const img = $('#map-img');
  img.style.width = (W * s) + 'px';
  img.style.height = (H * s) + 'px';
  const layer = $('#marker-layer');
  layer.style.width = (W * s) + 'px';
  layer.style.height = (H * s) + 'px';
  layer.querySelectorAll('.marker').forEach(m => {
    m.style.left = (Number(m.dataset.x) * s) + 'px';
    m.style.top = (Number(m.dataset.y) * s) + 'px';
  });
  layer.querySelectorAll('.landmark-label').forEach(l => {
    l.style.left = (Number(l.dataset.x) * s) + 'px';
    l.style.top = (Number(l.dataset.y) * s) + 'px';
  });
  layer.querySelectorAll('.ripple').forEach(ri => {
    ri.style.left = (Number(ri.dataset.x) * s) + 'px';
    ri.style.top = (Number(ri.dataset.y) * s) + 'px';
  });
  layer.querySelectorAll('.area-marker').forEach(a => {
    a.setAttribute('width', W * s);
    a.setAttribute('height', H * s);
  });
  renderPlayerPos();
  syncUi();
}

/* ---------------- 玩家位置 ---------------- */
function renderPlayer() {
  const el = $('#player-marker');
  if (!state.player || !state.floors[state.floor]) {
    el.hidden = true;
    updateFloorUI();
    return;
  }
  el.hidden = false;
  const arrow = $('#player-arrow');
  const dot = $('#player-dot');
  const hasHeading = state.player.heading !== null && state.player.heading !== undefined && Number.isFinite(Number(state.player.heading));
  arrow.hidden = !hasHeading;
  dot.hidden = hasHeading;
  if (hasHeading) arrow.style.transform = `rotate(${Number(state.player.heading)}deg)`;

  const pf = state.player.floor !== null && state.player.floor !== undefined ? String(state.player.floor) : null;
  if (state.autoFloor && pf && state.floors[pf]) {
    // 手动点层后，只有玩家真的换层了才恢复自动跟随，避免拖拽视角时被瞬间拉回。
    const pinned = state.manualFloor !== null && state.manualFromPlayer === pf;
    if (!pinned) {
      state.manualFloor = null;
      state.manualFromPlayer = null;
      if (pf !== String(state.floor)) {
        setFloor(pf, true);
        return;
      }
    }
  }
  renderPlayerPos();
  updateFloorUI();
}

function renderPlayerPos() {
  const el = $('#player-marker');
  if (!state.player || el.hidden) return;
  const f = state.floors[state.floor];
  el.style.left = (state.player.x * state.scale) + 'px';
  el.style.top = (state.player.y * state.scale) + 'px';
}

function centerOnPlayer() {
  if (!state.player || !state.floors[state.floor]) return;
  const vp = $('#viewport');
  const r = vp.getBoundingClientRect();
  state.scale = Math.max(state.scale, Math.min(3, Math.max(state.minScale, 1.2)));
  state.x = r.width / 2 - state.player.x * state.scale;
  state.y = r.height / 2 - state.player.y * state.scale;
  applyTransform();
}

/* ---------------- 平移缩放 ---------------- */
function fitMap() {
  const f = state.floors[state.floor];
  if (!f) return;
  const W = Number(f.width), H = Number(f.height);
  const vp = $('#viewport');
  const r = vp.getBoundingClientRect();
  state.minScale = Math.min(r.width / W, r.height / H) * 0.9;
  state.scale = state.minScale;
  state.x = (r.width - W * state.scale) / 2;
  state.y = (r.height - H * state.scale) / 2;
  applyTransform();
  syncUi();
}

/* 同步大地图 UI 状态到后端（供小地图实时同步）。
   持续节流而不是防抖：拖动/滚轮期间也保持约 30Hz 推送，松手后无需再等防抖尾巴。 */
let uiSyncTimer = null;
function postUiState() {
  const f = state.floors[state.floor];
  if (!f) return;
  const W = Number(f.width), H = Number(f.height);
  const vp = $('#viewport');
  const r = vp.getBoundingClientRect();
  const fit = Math.min(r.width / W, r.height / H);
  const zoom = fit > 0 ? state.scale / fit : 1;
  const loot = lootSelection();
  api('/api/ui/state', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      map_id: state.mapId, floor: state.floor,
      zoom: Math.max(0.5, Math.min(8, zoom)),
      filters: state.filters, show_marker_names: state.showMarkerNames,
      loot_containers: loot.containers.slice(), loot_loose: loot.loose.slice(),
      follow: !!state.autoFloor && state.manualFloor === null
    })
  }).catch(() => {});
}
function syncUi() {
  if (uiSyncTimer) return;
  uiSyncTimer = setTimeout(() => {
    uiSyncTimer = null;
    postUiState();
  }, 30);
}

function bindUI() {
  // F11 是部分玩家的游戏内截图键。主界面只拦截浏览器全屏默认行为，
  // 不阻止按键录制，也不影响 SendInput 把同一按键发送给前台游戏。
  document.addEventListener('keydown', (e) => {
    if (e.key !== 'F11' && e.code !== 'F11') return;
    e.preventDefault();
    const active = document.activeElement;
    const recording = active && active.dataset && active.dataset.recording === '1';
    if (!recording) e.stopImmediatePropagation();
  }, true);

  const vp = $('#viewport');
  vp.addEventListener('mousedown', (e) => {
    if (e.button !== 0) return;
    state.dragging = true; state.lastX = e.clientX; state.lastY = e.clientY;
    vp.classList.add('dragging');
  });
  window.addEventListener('mousemove', (e) => {
    if (!state.dragging) return;
    state.x += e.clientX - state.lastX;
    state.y += e.clientY - state.lastY;
    state.lastX = e.clientX; state.lastY = e.clientY;
    applyTransform();
  });
  window.addEventListener('mouseup', () => { state.dragging = false; vp.classList.remove('dragging'); });

  vp.addEventListener('wheel', (e) => {
    e.preventDefault();
    if (e.altKey) {
      const dir = e.deltaY < 0 ? 1 : -1;
      const idx = state.floorOrder.indexOf(state.floor);
      const next = state.floorOrder[idx + dir];
      if (next) setFloor(next);
      return;
    }
    const r = vp.getBoundingClientRect();
    const px = e.clientX - r.left, py = e.clientY - r.top;
    const old = state.scale;
    const factor = e.deltaY < 0 ? 1.16 : 0.86;
    state.scale = Math.max(state.minScale * 0.5, Math.min(8, state.scale * factor));
    state.x = px - (px - state.x) * (state.scale / old);
    state.y = py - (py - state.y) * (state.scale / old);
    applyTransform();
  }, { passive: false });

  document.querySelectorAll('[data-zoom]').forEach(b => {
    b.onclick = () => {
      const r = vp.getBoundingClientRect();
      const old = state.scale;
      const factor = b.dataset.zoom === 'in' ? 1.3 : 0.77;
      state.scale = Math.max(state.minScale * 0.5, Math.min(8, state.scale * factor));
      state.x = r.width / 2 - (r.width / 2 - state.x) * (state.scale / old);
      state.y = r.height / 2 - (r.height / 2 - state.y) * (state.scale / old);
      applyTransform();
    };
  });
  $('#btn-fit').onclick = fitMap;
  $('#btn-center').onclick = centerOnPlayer;

  $('#btn-locate').onclick = () => api('/api/locate/once', { method: 'POST' });
  const calibBtn = $('#floor-calib');
  if (calibBtn) calibBtn.onclick = calibrateFloor;
  $('#auto-floor-toggle').onchange = async (e) => {
    state.autoFloor = e.target.checked;
    if (state.autoFloor) {
      // 重新开启时立刻回到玩家所在楼层。
      state.manualFloor = null;
      state.manualFromPlayer = null;
      const pf = state.player && state.player.floor !== null && state.player.floor !== undefined
        ? String(state.player.floor) : null;
      if (pf && state.floors[pf]) setFloor(pf, true);
    }
    updateFloorUI();
    try {
      const r = await api('/api/config', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ auto_floor: state.autoFloor })
      });
      if (r) { state.cfg = r; loadSettings(r); }
    } catch (err) { /* 状态已本地生效，失败时下次轮询会纠正 */ }
  };
  $('#tracking-toggle').onchange = (e) => {
    api('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ tracking: e.target.checked }) });
  };
  $('#show-objectives').onchange = (e) => { state.showObjectives = e.target.checked; renderTasks(); };
  $('#show-marker-names').onchange = (e) => { state.showMarkerNames = e.target.checked; renderMarkers(); };
  $('#hide-completed').onchange = () => renderTasks();
  $('#only-accepted').onchange = () => renderTasks();
  $('#task-search').oninput = () => renderTasks();
  document.querySelectorAll('.loot-tab').forEach(b => {
    b.onclick = () => {
      state.lootTab = b.dataset.lootTab;
      document.querySelectorAll('.loot-tab').forEach(x => x.classList.toggle('is-active', x === b));
      renderLootPanel();
    };
  });
  $('#loot-search').oninput = () => renderLootPanel();
  $('#loot-clear').onclick = () => {
    state.lootSelections[state.mapId] = { containers: [], loose: [] };
    saveLootSelection();
    renderLootPanel();
    renderMarkers();
  };

  // 钥匙搜索（防抖）
  let keySearchTimer = null;
  $('#key-search').oninput = () => {
    clearTimeout(keySearchTimer);
    const q = $('#key-search').value.trim();
    if (!q) { $('#key-results').innerHTML = ''; return; }
    keySearchTimer = setTimeout(() => searchKeys(q), 250);
  };
  $('#btn-settings').onclick = () => { $('#settings-modal').hidden = false; refreshHotkeyStatus(); };
  $('#btn-close-settings').onclick = () => { $('#settings-modal').hidden = true; };
  $('#settings-modal').addEventListener('click', (e) => { if (e.target.id === 'settings-modal') $('#settings-modal').hidden = true; });
  $('#btn-save-settings').onclick = saveSettings;
  $('#btn-detect-dirs').onclick = detectDirs;

  $('#popup-backdrop').onclick = closePopup;

  // lightbox
  // lightbox：点击任意处（含图片）即可关闭
  $('#lightbox').onclick = () => closeLightbox();
  $('#lightbox-close').onclick = closeLightbox;

  $('#btn-minimap').onclick = () => api('/api/minimap/toggle', { method: 'POST' });

  // 小地图位置微调：箭头步长 8px，按住 Shift 走 1px
  document.querySelectorAll('.nudge-pad .nudge').forEach(btn => {
    btn.onclick = (e) => {
      const unit = e.shiftKey ? 1 : 8;
      const sx = Math.sign(Number(btn.dataset.dx) || 0);
      const sy = Math.sign(Number(btn.dataset.dy) || 0);
      nudgeMinimap(sx * unit, sy * unit);
    };
  });
  const offsetReset = $('#btn-minimap-offset-reset');
  if (offsetReset) {
    offsetReset.onclick = async () => {
      const r = await api('/api/minimap/offset/reset');
      updateOffsetLabel(r.minimap || {});
    };
  }
  const lockChk = $('#cfg-minimap-locked');
  if (lockChk) {
    // 即时生效：不用点保存，切完就能拖（或立刻恢复穿透）
    lockChk.onchange = async () => {
      await api('/api/config', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ minimap_locked: lockChk.checked }),
      });
    };
  }
  const hkReload = $('#btn-hotkey-reload');
  if (hkReload) {
    hkReload.onclick = async () => {
      await api('/api/hotkeys/reload');
      setTimeout(refreshHotkeyStatus, 250);
    };
  }

  // 按键录制：左键点击进入录制，右键清除
  ['#cfg-screenshot-key', '#cfg-hotkey-minimap', '#cfg-hotkey-lock', '#cfg-hotkey-tracking', '#cfg-hotkey-zoomin', '#cfg-hotkey-zoomout'].forEach(sel => {
    setupKeyRecorder($(sel));
  });
}

async function searchKeys(q) {
  try {
    const r = await fetch('/api/keys/search?q=' + encodeURIComponent(q));
    const list = await r.json();
    const wrap = $('#key-results');
    if (!list.length) { wrap.innerHTML = '<div class="key-empty">未找到</div>'; return; }
    wrap.innerHTML = list.map((k, i) =>
      `<div class="key-item" data-i="${i}"><div class="key-title">${esc(k.title)}</div><div class="key-map">${esc(k.map_name)} · ${esc(k.floor)}层</div></div>`
    ).join('');
    wrap.querySelectorAll('.key-item').forEach(el => {
      el.onclick = () => focusKey(list[Number(el.dataset.i)]);
    });
  } catch (e) { /* ignore */ }
}

async function focusKey(key) {
  if (!key) return;
  $('#key-results').innerHTML = '';
  if (key.map_id !== state.mapId) {
    await selectMap(key.map_id);
  }
  if (state.floors[key.floor]) setFloor(key.floor);
  const f = state.floors[state.floor];
  if (!f) return;
  const vp = $('#viewport');
  const r = vp.getBoundingClientRect();
  state.scale = Math.min(3, Math.max(state.minScale, 2.2));
  state.x = r.width / 2 - key.x * state.scale;
  state.y = r.height / 2 - key.y * state.scale;
  applyTransform();
  showRipple(key.x, key.y);
}

function showRipple(x, y) {
  const layer = $('#marker-layer');
  layer.querySelectorAll('.ripple').forEach(e => e.remove());
  const el = document.createElement('div');
  el.className = 'ripple';
  el.dataset.x = x; el.dataset.y = y;
  el.style.left = (x * state.scale) + 'px';
  el.style.top = (y * state.scale) + 'px';
  layer.appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

function keyName(key, code) {
  if (key === ' ') return 'Space';
  if (key.length === 1) return key.toUpperCase();
  const map = { ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right',
    PrintScreen: 'PrintScreen', Delete: 'Delete', Insert: 'Insert', Home: 'Home', End: 'End',
    PageUp: 'PageUp', PageDown: 'PageDown', Escape: 'Esc', Enter: 'Enter', Tab: 'Tab',
    Backspace: 'Backspace', CapsLock: 'CapsLock', ScrollLock: 'ScrollLock', NumLock: 'NumLock' };
  if (map[key]) return map[key];
  if (code && /^F\d+$/.test(code)) return code;
  if (/^Digit\d$/.test(code)) return code.replace('Digit', '');
  if (/^Numpad\d$/.test(code)) return 'Num' + code.replace('Numpad', '');
  return key;
}

function setupKeyRecorder(input) {
  if (!input) return;
  input.setAttribute('readonly', 'readonly');
  input.placeholder = '左键点击录制 · 右键清除';
  input.addEventListener('focus', () => {
    input.dataset.recording = '1';
    input.dataset.orig = input.value;
    input.value = '';
    input.placeholder = '⌨ 按下按键…';
  });
  input.addEventListener('keydown', (e) => {
    if (input.dataset.recording !== '1') return;
    e.preventDefault(); e.stopPropagation();
    const mods = [];
    if (e.ctrlKey) mods.push('Ctrl');
    if (e.altKey) mods.push('Alt');
    if (e.shiftKey) mods.push('Shift');
    const nm = keyName(e.key, e.code);
    if (['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) return;
    if (!nm || nm === 'Control' || nm === 'Alt' || nm === 'Shift') return;
    mods.push(nm);
    input.value = mods.join('+');
    input.dataset.recording = '0';
    input.blur();
  });
  input.addEventListener('blur', () => {
    if (input.dataset.recording === '1' && input.dataset.orig !== undefined) {
      if (!input.value) input.value = input.dataset.orig;
    }
    input.dataset.recording = '0';
    if (!input.value) input.placeholder = '左键点击录制 · 右键清除';
  });
  input.addEventListener('contextmenu', (e) => {
    e.preventDefault();
    input.value = '';
    input.dataset.recording = '0';
    input.blur();
  });
}

async function refreshHotkeyStatus() {
  const el = $('#hotkey-status');
  if (!el) return;
  try {
    const r = await api('/api/hotkeys/state');
    const items = Object.values(r.hotkeys || {});
    if (!r.alive) { el.textContent = '⚠ 快捷键监听线程未运行，请重启程序'; return; }
    if (!items.length) { el.textContent = '快捷键状态：尚未注册'; return; }
    const bad = items.filter(x => !x.ok);
    if (!bad.length) {
      el.textContent = `✅ ${items.length} 个全局快捷键已生效（游戏内可用；若游戏以管理员身份运行，本程序也要用管理员启动）`;
    } else {
      el.textContent = '⚠ 未生效：' + bad.map(x =>
        `${x.hotkey} — ${x.error || ''}`).join('；') +
        '。可改成别的组合，或关掉占用它的程序后点「重新注册」。';
    }
  } catch (e) { el.textContent = '快捷键状态：读取失败'; }
}

async function nudgeMinimap(dx, dy) {
  try {
    const r = await api(`/api/minimap/nudge?dx=${dx}&dy=${dy}`);
    if (r && r.minimap) updateOffsetLabel(r.minimap);
  } catch (e) { /* 悬浮图未启动时忽略 */ }
}

function updateOffsetLabel(mm) {
  const el = $('#minimap-offset-label');
  if (!el) return;
  el.textContent = `X ${mm.offset_x || 0} / Y ${mm.offset_y || 0}`;
}

function loadSettings(cfg) {
  $('#cfg-screenshot-dir').value = cfg.screenshot_dir || '';
  $('#cfg-log-dir').value = cfg.log_dir || '';
  $('#cfg-screenshot-key').value = cfg.screenshot_key || 'PrintScreen';
  $('#cfg-auto-locate').checked = !!cfg.auto_locate;
  $('#cfg-auto-delete').checked = !!cfg.auto_delete;
  $('#cfg-auto-delete-all').checked = !!cfg.auto_delete_all;
  $('#cfg-auto-map').checked = !!cfg.auto_map_switch;
  $('#cfg-auto-floor').checked = !!cfg.auto_floor;
  $('#cfg-track-interval').value = cfg.tracking_interval || 5;
  $('#tracking-toggle').checked = !!cfg.tracking;
  const bm = $('#cfg-boss-monitor');
  if (bm) bm.checked = cfg.boss_monitor !== false;
  const br = $('#cfg-boss-row');
  if (br) br.checked = cfg.minimap_boss_row !== false;
  $('#cfg-minimap-shape').value = cfg.minimap_shape || 'square';
  $('#cfg-minimap-position').value = cfg.minimap_position || 'free';
  const lockBox = $('#cfg-minimap-locked');
  if (lockBox) lockBox.checked = cfg.minimap_locked !== false;
  updateOffsetLabel({ offset_x: cfg.minimap_offset_x, offset_y: cfg.minimap_offset_y });
  $('#cfg-hotkey-minimap').value = cfg.hotkey_minimap || 'Ctrl+Shift+M';
  $('#cfg-hotkey-lock').value = cfg.hotkey_lock || 'Ctrl+Shift+L';
  $('#cfg-hotkey-tracking').value = cfg.hotkey_tracking || 'Ctrl+Shift+T';
  $('#cfg-hotkey-zoomin').value = cfg.hotkey_zoom_in || 'Ctrl+Shift+Up';
  $('#cfg-hotkey-zoomout').value = cfg.hotkey_zoom_out || 'Ctrl+Shift+Down';
}

async function saveSettings() {
  const cfg = {
    screenshot_dir: $('#cfg-screenshot-dir').value.trim(),
    log_dir: $('#cfg-log-dir').value.trim(),
    screenshot_key: $('#cfg-screenshot-key').value.trim() || 'PrintScreen',
    auto_locate: $('#cfg-auto-locate').checked,
    auto_delete: $('#cfg-auto-delete').checked,
    auto_delete_all: $('#cfg-auto-delete-all').checked,
    auto_map_switch: $('#cfg-auto-map').checked,
    auto_floor: $('#cfg-auto-floor').checked,
    tracking_interval: parseInt($('#cfg-track-interval').value || '5', 10),
    tracking: $('#tracking-toggle').checked,
    boss_monitor: $('#cfg-boss-monitor') ? $('#cfg-boss-monitor').checked : true,
    minimap_boss_row: $('#cfg-boss-row') ? $('#cfg-boss-row').checked : true,
    minimap_shape: $('#cfg-minimap-shape').value,
    minimap_position: $('#cfg-minimap-position').value,
    minimap_locked: $('#cfg-minimap-locked') ? $('#cfg-minimap-locked').checked : false,
    hotkey_minimap: $('#cfg-hotkey-minimap').value.trim(),
    hotkey_lock: $('#cfg-hotkey-lock').value.trim(),
    hotkey_tracking: $('#cfg-hotkey-tracking').value.trim(),
    hotkey_zoom_in: $('#cfg-hotkey-zoomin').value.trim(),
    hotkey_zoom_out: $('#cfg-hotkey-zoomout').value.trim(),
  };
  const r = await api('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cfg) });
  loadSettings(r);
  state.cfg = r;
  state.autoFloor = !!r.auto_floor;
  if (state.autoFloor) {
    state.manualFloor = null;
    state.manualFromPlayer = null;
    const pf = state.player && state.player.floor !== null && state.player.floor !== undefined
      ? String(state.player.floor) : null;
    if (pf && state.floors[pf]) setFloor(pf, true);
  }
  updateFloorUI();
  $('#settings-modal').hidden = true;
}

async function detectDirs() {
  const r = await api('/api/detect-dirs');
  if (r.screenshot_dir) $('#cfg-screenshot-dir').value = r.screenshot_dir;
  if (r.log_dir) $('#cfg-log-dir').value = r.log_dir;
  else alert('未自动探测到日志目录，请手动填写游戏安装目录下的 Logs 文件夹。');
}

/* ---------------- 弹窗 + lightbox ---------------- */
function openPopup(mk) {
  const el = $('#popup');
  let html = `<button class="popup-close" onclick="closePopup()">×</button>`;
  html += `<div class="popup-head"><div class="popup-title">${esc(mk.title || '')}</div>`;
  const subtitles = [];
  if (mk.task_id && state.taskTitles[mk.task_id]) subtitles.push(state.taskTitles[mk.task_id]);
  (mk.story_relations || []).forEach(r => { if (r.storyline_title) subtitles.push(r.storyline_title); });
  if (subtitles.length) html += `<div class="popup-sub">${esc([...new Set(subtitles)].join(' · '))}</div>`;
  html += `</div>`;
  if (mk.description) html += `<div class="popup-desc">${esc(mk.description)}</div>`;
  const imgs = (mk.image_urls || []).filter(Boolean);
  if (imgs.length) {
    html += `<div class="popup-images">` + imgs.map(u => `<img src="${u}" loading="lazy" data-full="${u}" title="点击放大">`).join('') + `</div>`;
  }
  const links = [];
  if (mk.boss_id) links.push({ t: '查看 BOSS 详情', u: SITE + '/boss/' + mk.boss_id });
  if (mk.task_id) links.push({ t: '查看任务攻略', u: SITE + '/task/' + mk.task_id });
  if (mk.key_item_id) links.push({ t: '查看钥匙详情', u: SITE + '/item/' + mk.key_item_id });
  if (mk.item_id) links.push({ t: '查看物品详情', u: SITE + '/item/' + mk.item_id });
  (mk.story_relations || []).forEach(r => { if (r.href) links.push({ t: '查看剧情攻略：' + (r.storyline_title || ''), u: SITE + r.href }); });
  if (links.length) {
    html += `<div class="popup-links">` + links.map(l => `<a href="${l.u}" target="_blank" rel="noopener">↗ ${esc(l.t)}</a>`).join('') + `</div>`;
  }
  // boss 信息区（异步加载）
  if (mk.boss_id) html += `<div class="popup-boss" id="popup-boss" data-boss="${esc(mk.boss_id)}"><div class="popup-boss-loading">BOSS 信息加载中…</div></div>`;
  el.innerHTML = html;
  el.hidden = false;
  $('#popup-backdrop').hidden = false;
  el.querySelectorAll('.popup-images img').forEach(im => {
    im.onclick = (e) => { e.stopPropagation(); openLightbox(im.dataset.full); };
  });
  if (mk.boss_id) loadBossInfo(mk.boss_id);
}

async function loadBossInfo(bossId) {
  const box = $('#popup-boss');
  if (!box) return;
  stopBossLive();
  try {
    const b = await api('/api/boss/' + bossId);
    if (!b || !b.name) { box.innerHTML = ''; return; }
    box.dataset.boss = bossId;
    let html = bossLiveHtml(b.live, b.live_supported);
    // 刷新率
    const rates = (b.spawns || []).map(s => s.rate).filter(Boolean);
    const rateText = rates.length ? [...new Set(rates)].join(' / ') : '未知';
    html += `<div class="boss-rate">刷新率：<b>${esc(rateText)}</b></div>`;
    // 刷新区域
    const areas = [...new Set((b.spawns || []).map(s => s.areas).filter(Boolean))];
    if (areas.length) html += `<div class="boss-areas">${esc(areas.join('；'))}</div>`;
    // 装备缩略
    const equip = (b.equipment || []).slice(0, 12);
    if (equip.length) {
      html += `<div class="boss-equip-title">装备（${b.equipment.length}）</div><div class="boss-equip-grid">`;
      equip.forEach(it => {
        html += `<a class="boss-equip-card" href="${SITE}/item/${it.id}" target="_blank" rel="noopener" title="${esc(it.name)}"><img src="${it.image}" loading="lazy"><span>${esc(it.name)}</span></a>`;
      });
      html += `</div>`;
    }
    // 武器
    const guns = (b.firearms || []).slice(0, 6);
    if (guns.length) {
      html += `<div class="boss-equip-title">武器（${b.firearms.length}）</div><div class="boss-equip-grid">`;
      guns.forEach(g => {
        html += `<a class="boss-equip-card" href="${SITE}/item/${g.id}" target="_blank" rel="noopener" title="${esc(g.name)}"><img src="${g.image}" loading="lazy"><span>${esc(g.name)}</span></a>`;
      });
      html += `</div>`;
    }
    box.innerHTML = html;
    startBossLive(bossId);
  } catch (e) {
    if (box) box.innerHTML = '<div class="popup-boss-loading">BOSS 信息加载失败</div>';
  }
}

/* 弹窗里的「本局刷没刷」横幅 */
const BOSS_DOT = {
  spawned: '#22c55e', cleared: '#788494', planned: '#ef4444',
  not_planned: '#788494', unknown: '#5b6676',
};

function bossLiveHtml(live, supported) {
  if (supported === false) {
    return `<div class="boss-live s-unknown"><span class="dot" style="background:${BOSS_DOT.unknown}"></span>
      <b>本局状态：暂不支持</b><span class="sub">该首领的日志识别尚未适配</span></div>`;
  }
  if (!live) {
    return `<div class="boss-live s-unknown"><span class="dot" style="background:${BOSS_DOT.unknown}"></span>
      <b>本局状态：暂无数据</b><span class="sub">需在战局中并开启 AI 详细日志</span></div>`;
  }
  const s = live.state || 'unknown';
  const label = BOSS_LABEL[s] || '待判定';
  const parts = [];
  if (s === 'spawned' || s === 'cleared') {
    parts.push(`存活 ${live.alive} · 已击杀 ${live.dead}`);
  }
  if (live.points && live.points.length) parts.push(`图上红点 ${live.points.length} 处`);
  if (live.zone) parts.push(`区域 ${live.zone}`);
  if (!live.in_raid) parts.push(live.has_ai_data ? '当前不在战局' : '未检测到 AI 详细日志');
  return `<div class="boss-live s-${s}" id="boss-live-box">
    <span class="dot" style="background:${BOSS_DOT[s] || BOSS_DOT.unknown}"></span>
    <b>本局状态：${esc(live.text || label)}</b>
    ${parts.length ? `<span class="sub">${esc(parts.join(' · '))}</span>` : ''}
    </div>`;
}

let bossLiveTimer = null;
function stopBossLive() {
  if (bossLiveTimer) { clearInterval(bossLiveTimer); bossLiveTimer = null; }
}
function startBossLive(bossId) {
  stopBossLive();
  bossLiveTimer = setInterval(async () => {
    const box = $('#popup-boss');
    if (!box || $('#popup').hidden) { stopBossLive(); return; }
    try {
      const b = await api('/api/boss/' + bossId);
      const holder = document.createElement('div');
      holder.innerHTML = bossLiveHtml(b.live, b.live_supported);
      const fresh = holder.firstElementChild;
      const old = $('#boss-live-box') || box.querySelector('.boss-live');
      if (fresh && old) old.replaceWith(fresh);
    } catch (e) { /* ignore */ }
  }, 2500);
}

function closePopup() {
  stopBossLive();
  $('#popup').hidden = true;
  $('#popup-backdrop').hidden = true;
}

function openLightbox(src) {
  $('#lightbox-img').src = src;
  $('#lightbox').hidden = false;
}
function closeLightbox() {
  $('#lightbox').hidden = true;
  $('#lightbox-img').src = '';
}

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/* ---------- 物资刷新点 ---------- */
function lootMapData() {
  return state.lootData && state.lootData.maps ? state.lootData.maps[state.mapId] : null;
}

function lootPointFloors(kind, key) {
  const data = lootMapData();
  if (!data) return [];
  const floors = new Set();
  if (kind === 'containers') {
    (data.containers || []).forEach(p => { if (p.type === key) floors.add(String(p.floor)); });
  } else {
    (data.loose || []).forEach(p => {
      if ((p.items || []).includes(key)) floors.add(String(p.floor));
    });
  }
  return [...floors];
}

function renderLootPanel() {
  const wrap = $('#loot-list');
  if (!wrap) return;
  document.querySelectorAll('.loot-tab').forEach(b => {
    b.classList.toggle('is-active', b.dataset.lootTab === state.lootTab);
  });
  const sel = lootSelection();
  $('#loot-active').textContent = sel.containers.length + sel.loose.length
    ? `已选 ${sel.containers.length + sel.loose.length}` : '';
  const data = lootMapData();
  if (!data) {
    wrap.innerHTML = '<div class="loot-empty">该地图暂无物资数据</div>';
    return;
  }
  const q = ($('#loot-search').value || '').trim().toLowerCase();
  const isContainer = state.lootTab === 'containers';
  const rows = (isContainer ? data.containerTypes : data.looseItems) || [];
  const filtered = rows.filter(it => {
    if (!q) return true;
    return (String(it.name || '') + ' ' + String(it.shortName || '') + ' ' + String(it.key || '')).toLowerCase().includes(q);
  });
  if (!filtered.length) {
    wrap.innerHTML = `<div class="loot-empty">${rows.length ? '没有匹配项' : (isContainer ? '该地图没有容器数据' : '该地图没有散落物资数据')}</div>`;
    return;
  }
  const selected = isContainer ? sel.containers : sel.loose;
  wrap.innerHTML = filtered.map(it => {
    const key = String(isContainer ? it.key : it.id);
    const name = it.name || it.shortName || key;
    const checked = selected.includes(key);
    let iconHtml;
    if (isContainer) {
      iconHtml = `<span class="li-icon li-glyph">${CONTAINER_GLYPHS[key] || '📦'}</span>`;
    } else if (it.icon) {
      iconHtml = `<img class="li-icon" src="${it.icon}" alt="">`;
    } else {
      iconHtml = '<span class="li-icon li-glyph">📦</span>';
    }
    return `<label class="loot-item" title="${esc(name)}">
      <input type="checkbox" data-loot-kind="${isContainer ? 'containers' : 'loose'}" data-loot-key="${esc(key)}" ${checked ? 'checked' : ''}>
      ${iconHtml}
      <span class="li-name">${esc(isContainer ? name : (it.shortName || name))}</span>
      <span class="li-count">${it.count || 0}</span>
    </label>`;
  }).join('');
  wrap.querySelectorAll('input[data-loot-key]').forEach(inp => {
    inp.onchange = () => {
      const kind = inp.dataset.lootKind;
      const cur = lootSelection();
      const arr = cur[kind];
      const key = inp.dataset.lootKey;
      const idx = arr.indexOf(key);
      if (inp.checked && idx < 0) arr.push(key);
      if (!inp.checked && idx >= 0) arr.splice(idx, 1);
      saveLootSelection();
      $('#loot-active').textContent = cur.containers.length + cur.loose.length
        ? `已选 ${cur.containers.length + cur.loose.length}` : '';
      if (inp.checked) {
        const floors = lootPointFloors(kind, key);
        if (floors.length && !floors.includes(String(state.floor))) {
          setFloor(floors[0]);
          return;
        }
      }
      renderMarkers();
    };
  });
}

/* ---------- 任务/剧情单位置标记 ---------- */
function taskMarkerList(task) {
  const id = String(task.id);
  const storyId = id.replace(/^unlock:/, '');
  return state.markers.filter(m => {
    if (m.marker_type === 'label') return false;
    if (m.task_id && String(m.task_id) === id) return true;
    if ((m.story_objective_ids || []).some(x => String(x) === id)) return true;
    if ((m.story_unlock_ids || []).some(x => String(x) === storyId)) return true;
    return false;
  }).filter(m => Number.isFinite(Number(m.x)) && Number.isFinite(Number(m.y)));
}

function targetBaseLabel(mk) {
  const desc = String(mk.description || '').split(/\r?\n/)[0].trim();
  const text = desc || mk.title || '目标位置';
  return text.length > 22 ? text.slice(0, 21) + '…' : text;
}

function floorDisplay(key) {
  const f = state.floors[key];
  if (f && f.name) return f.name;
  return String(key) === '-1' ? '地下1层' : String(key) + '层';
}

function toggleTaskTarget(markerId) {
  const idx = state.selectedTargets.indexOf(String(markerId));
  if (idx >= 0) {
    state.selectedTargets.splice(idx, 1);
    saveSelectedTargets();
    renderTasks();
    renderMarkers();
    return;
  }
  const mk = state.markers.find(m => String(m.id) === String(markerId));
  if (!mk) return;
  state.selectedTargets.push(String(markerId));
  saveSelectedTargets();
  if (state.floors[mk.floor_key] && String(state.floor) !== String(mk.floor_key)) {
    setFloor(String(mk.floor_key));
  }
  renderTasks();
  renderMarkers();
  focusTargetMarker(mk);
}

function focusTargetMarker(mk) {
  const f = state.floors[state.floor];
  if (!f) return;
  const vp = $('#viewport');
  const r = vp.getBoundingClientRect();
  const scale = Math.max(state.scale, Math.max(1.3, state.minScale * 1.6));
  state.scale = Math.min(3.2, scale);
  state.x = r.width / 2 - Number(mk.x) * state.scale;
  state.y = r.height / 2 - Number(mk.y) * state.scale;
  applyTransform();
  showRipple(Number(mk.x), Number(mk.y));
}

/* ---------------- 任务面板 ---------------- */
function renderTasks() {
  const wrap = $('#task-list');
  const q = ($('#task-search').value || '').trim().toLowerCase();
  const hideDone = $('#hide-completed').checked;
  const onlyAccepted = $('#only-accepted').checked;

  const filtered = state.tasks.filter(t => {
    if (hideDone && state.completed[t.id]) return false;
    if (onlyAccepted && !state.accepted[t.id]) return false;
    if (q) {
      const hay = ((t.title || '') + ' ' + (t.trader || '') + ' ' + (t.objectives || []).join(' ')).toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  $('#task-count').textContent = `(${filtered.length}/${state.tasks.length})`;
  wrap.innerHTML = filtered.map(t => {
    const isStory = t.isStory;
    const done = !!state.completed[t.id];
    const accepted = !!state.accepted[t.id];
    const targets = taskMarkerList(t);
    const labelCounts = {};
    targets.forEach(m => {
      const base = targetBaseLabel(m);
      labelCounts[base] = (labelCounts[base] || 0) + 1;
    });
    const labelSeen = {};
    const targetHtml = targets.length ? `<div class="task-targets">` + targets.map(m => {
      const base = targetBaseLabel(m);
      labelSeen[base] = (labelSeen[base] || 0) + 1;
      const label = labelCounts[base] > 1 ? `${base} #${labelSeen[base]}` : base;
      const selected = state.selectedTargets.includes(String(m.id));
      return `<button class="task-target ${selected ? 'is-selected' : ''}" data-target="${esc(m.id)}" data-floor="${esc(m.floor_key)}" title="${esc((m.description || label).trim())}">
        <span class="tt-mark">${selected ? '✓' : '+'}</span>
        <span class="tt-label">${esc(label)}</span>
        <span class="tt-floor">${esc(floorDisplay(m.floor_key))}</span>
      </button>`;
    }).join('') + `</div>` : '';
    const floors = targets.length ? '' : (t.floors || []).map(fl => `<button class="task-floor" data-floor="${fl.floor}" data-task="${esc(t.id)}">${fl.label || fl.floor + '层'}</button>`).join('');
    const obj = state.showObjectives && t.objectives && t.objectives.length ? `<div class="task-obj">${esc(t.objectives.join(' '))}</div>` : '';
    const guide = t.detail ? `<a class="task-guide" href="${SITE + t.detail}" target="_blank" rel="noopener" onclick="event.stopPropagation()">↗ 详细攻略</a>` : '';
    return `<div class="task-row ${isStory ? 'is-story' : ''} ${done ? 'is-completed' : ''}" data-task="${esc(t.id)}">
      <div class="task-title">${esc(t.title || t.id)}</div>
      <div class="task-trader">${esc(t.trader || '')}</div>
      ${obj}
      ${targetHtml}
      ${floors ? `<div class="task-floors">${floors}</div>` : ''}
      ${guide}
      <div class="task-actions">
        <button class="task-accepted ${accepted ? 'is-accepted' : ''}" data-accepted="${esc(t.id)}">${accepted ? '✓ 已接取' : '+ 标记已接取'}</button>
        <button class="task-complete ${done ? 'is-done' : ''}" data-complete="${esc(t.id)}">${done ? '✓ 已完成' : (isStory ? '标记完成剧情' : '标记完成任务')}</button>
      </div>
    </div>`;
  }).join('');

  wrap.querySelectorAll('.task-row').forEach(row => {
    row.onclick = (e) => { if (e.target.closest('.task-complete') || e.target.closest('.task-accepted') || e.target.closest('.task-floor') || e.target.closest('.task-guide') || e.target.closest('.task-target')) return; focusTask(row.dataset.task); };
  });
  wrap.querySelectorAll('.task-accepted').forEach(b => {
    b.onclick = (e) => {
      e.stopPropagation();
      const id = b.dataset.accepted;
      if (state.accepted[id]) delete state.accepted[id];
      else state.accepted[id] = true;
      saveAccepted();
      renderTasks();
    };
  });
  wrap.querySelectorAll('.task-target').forEach(b => {
    b.onclick = (e) => { e.stopPropagation(); toggleTaskTarget(b.dataset.target); };
  });
  wrap.querySelectorAll('.task-floor').forEach(b => {
    b.onclick = (e) => { e.stopPropagation(); setFloor(b.dataset.floor); focusTask(b.dataset.task, b.dataset.floor); };
  });
  wrap.querySelectorAll('.task-complete').forEach(b => {
    b.onclick = (e) => {
      e.stopPropagation();
      const id = b.dataset.complete;
      if (state.completed[id]) delete state.completed[id]; else state.completed[id] = true;
      saveCompleted();
      renderTasks();
    };
  });
}

function focusTask(id, forceFloor) {
  const floor = forceFloor || state.floor;
  const related = state.markers.filter(m => {
    if (String(m.task_id) === id) return true;
    if (m.story_objective_ids && m.story_objective_ids.includes(id)) return true;
    if (m.story_unlock_ids && m.story_unlock_ids.includes(id.replace(/^unlock:/, ''))) return true;
    return false;
  });
  if (!related.length) return;
  const pts = related.filter(m => m.marker_type !== 'area').map(m => ({ x: Number(m.x), y: Number(m.y) }));
  if (!pts.length) return;
  const xs = pts.map(p => p.x), ys = pts.map(p => p.y);
  const left = Math.min(...xs), right = Math.max(...xs), top = Math.min(...ys), bottom = Math.max(...ys);
  const f = state.floors[floor];
  if (!f) return;
  const vp = $('#viewport');
  const r = vp.getBoundingClientRect();
  const boundsScale = Math.min(r.width / (right - left || 1), r.height / (bottom - top || 1)) * 0.6;
  state.scale = Math.max(state.minScale, Math.min(2, boundsScale));
  state.x = r.width / 2 - (left + right) / 2 * state.scale;
  state.y = r.height / 2 - (top + bottom) / 2 * state.scale;
  applyTransform();
  if (related[0]) openPopup(related[0]);
}

/* 悬浮地图已改为独立置顶窗口（/floating），由后端窗口控制器管理 */

init();
