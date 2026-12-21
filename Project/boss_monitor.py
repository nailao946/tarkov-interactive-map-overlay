# -*- coding: utf-8 -*-
"""
战局首领（BOSS）刷新状态监听。

移植自开源项目 tarkov-boss（MIT）的 BossMonitor.Core.LogReader / Catalog 逻辑：
只以只读方式增量读取游戏 Logs 目录下的 aiData / application / backend / output 日志，
解析「计划刷新」「实际激活」「击杀」事件，重建当前战局的首领状态。

不读内存、不注入、不改游戏文件；唯一会写入的是用户主动点击「开启 AI 详细日志」时
对 Logging.config 的修改（自动备份，可一键恢复）。
"""
import json
import os
import re
import shutil
import threading
import time
from datetime import datetime, timedelta

# --------------------------------------------------------------------------
# 首领 / 地图 目录表
# --------------------------------------------------------------------------
BOSS_NAMES = {
    'bossKilla': 'Killa',
    'bossTagilla': 'Tagilla',
    'bossBully': 'Reshala',
    'bossKojaniy': 'Shturman',
    'bossGluhar': 'Glukhar',
    'bossSanitar': 'Sanitar',
    'bossKnight': 'Knight',
    'followerBigPipe': 'Big Pipe',
    'followerBirdEye': 'Birdeye',
    'bossZryachiy': 'Zryachiy',
    'bossBoar': 'Kaban',
    'bossKolontay': 'Kollontay',
    'bossPartisan': 'Partisan',
    'sectantPriest': '邪教祭司',
    'bossScourgeEventLab': 'Scourge',
    # 特殊 AI（不是首领，但同样可以在日志里确认）
    'exUsec': '游荡者',
    'pmcBot': '掠夺者',
    'infectedScreamer': '感染者',
    'infectedTagilla': '感染塔吉拉',
    'shooterBTR': 'BTR',
    # 破冰船 / 新版本追加的首领
    'bossWedge': 'The Wedge',
    'bossWedgeLab': 'The Wedge',
    'pmcBotBlackDiv': '黑色军团',
    'pmcBotBlackDivSeason': '黑色军团',
}

# 小地图一行状态里用的极短名（避免挤不下）
# 小地图状态条上用的极短名（中文更省地方，一行能多放两个）
BOSS_SHORT = {
    'bossKilla': '基拉',
    'bossTagilla': '塔吉拉',
    'bossBully': '瑞沙拉',
    'bossKojaniy': '什图尔',
    'bossGluhar': '格鲁哈',
    'bossSanitar': '萨尼塔',
    'bossKnight': '骑士',
    'bossPartisan': '游击',
    'bossZryachiy': '狙击',
    'bossBoar': '卡班',
    'bossKolontay': '科隆泰',
    'sectantPriest': '祭司',
    'bossWedge': '楔子',
    'bossWedgeLab': '楔子',
    'bossScourgeEventLab': '灾祸',
    'pmcBotBlackDiv': '黑团',
    'pmcBotBlackDivSeason': '黑团',
    'exUsec': '游荡者',
    'pmcBot': '掠夺者',
    'infectedScreamer': '感染',
    'infectedTagilla': '染塔',
    'shooterBTR': 'BTR',
}

# 地图（location 名）→ 该地图可能刷新的首领。与 tarkov-boss 一致。
DEFAULT_BOSSES = {
    'Interchange': ['bossKilla', 'bossTagilla'],
    'bigmap': ['bossBully', 'bossPartisan', 'bossKnight',
               'followerBigPipe', 'followerBirdEye', 'sectantPriest'],
    'Woods': ['bossKojaniy', 'bossPartisan', 'bossKnight',
              'followerBigPipe', 'followerBirdEye', 'sectantPriest'],
    'Shoreline': ['bossSanitar', 'bossPartisan', 'bossKnight',
                  'followerBigPipe', 'followerBirdEye', 'sectantPriest'],
    'RezervBase': ['bossGluhar'],
    'Lighthouse': ['bossZryachiy', 'bossPartisan', 'bossKnight',
                   'followerBigPipe', 'followerBirdEye'],
    'Sandbox': ['sectantPriest'],
    'factory4_day': ['bossTagilla', 'sectantPriest'],
    'factory4_night': ['bossTagilla', 'sectantPriest'],
    'laboratory': [],
    'TarkovStreets': ['bossBoar', 'bossKolontay'],
    'Icebreaker': ['bossWedge', 'pmcBotBlackDiv', 'bossKnight',
                   'followerBigPipe', 'followerBirdEye'],
}

# 小地图一行状态里需要展示的「特殊 AI」
MAP_SPECIAL_AI = {
    'Lighthouse': ['exUsec'],
    'RezervBase': ['pmcBot'],
    'laboratory': ['pmcBot'],
}

FOLLOWER_PARENT = {
    'followerBully': 'bossBully',
    'followerBullyBlackDiv': 'bossBully',
    'bossBullyBlackDiv': 'bossBully',
    'followerKojaniy': 'bossKojaniy',
    'followerSanitar': 'bossSanitar',
    'followerZryachiy': 'bossZryachiy',
    'followerBoar': 'bossBoar',
    'bossBoarSniper': 'bossBoar',
    'followerTagilla': 'bossTagilla',
    'followerScourgeEventLab': 'bossScourgeEventLab',
    'sectantWarrior': 'sectantPriest',
    'sectantOni': 'sectantPriest',
    'sectantPredvestnik': 'sectantPriest',
    'sectantPrizrak': 'sectantPriest',
}

BOSS_ROLES = set(BOSS_NAMES)


def _follower_parent(role):
    low = role.lower()
    if low.startswith('followergluhar'):
        return 'bossGluhar'
    if low.startswith('followerboar'):
        return 'bossBoar'
    if low.startswith('followerkolontay'):
        return 'bossKolontay'
    return FOLLOWER_PARENT.get(role, '')


def _is_boss(role):
    if role in BOSS_ROLES:
        return True
    if role.startswith('boss') or role.startswith('follower'):
        # 未收录的新首领（例如版本更新的 bossXxx）也当作首领处理
        if role.startswith('follower'):
            return _follower_parent(role) != ''
        return True
    return False


def boss_display_name(role):
    return BOSS_NAMES.get(role, role)


def parse_game_pos(raw):
    """日志里的 pos:(x, y, z) → (x, y, z)；解析失败返回 None。"""
    if not raw:
        return None
    parts = str(raw).split(',')
    if len(parts) < 3:
        return None
    try:
        return float(parts[0]), float(parts[1]), float(parts[2])
    except (TypeError, ValueError):
        return None


def canonical_map(location):
    loc = str(location or '').strip()
    if loc.lower() == 'sandbox_high':
        return 'Sandbox'
    return loc


# --------------------------------------------------------------------------
# 事件
# --------------------------------------------------------------------------
class _Ev(object):
    __slots__ = ('t', 'kind', 'value', 'extra', 'ident', 'bot', 'chance',
                 'file', 'line', 'key')


KIND_MATCH = 'Match'
KIND_MAP = 'Map'
KIND_START = 'Start'
KIND_END = 'End'
KIND_PLAN = 'Plan'
KIND_ACTIVE = 'Active'
KIND_HIT = 'Hit'
KIND_DISPOSE = 'Dispose'
KIND_DIED = 'Died'
KIND_ZONE = 'Zone'
KIND_GAMETIME = 'GameTime'
KIND_TIMER = 'RaidTimer'
KIND_LOCAL = 'LocalPlayer'

_TS_FMT = '%Y-%m-%d %H:%M:%S.%f'
_RE_GAMEDT = re.compile(r'RealDateTime:(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s+GameDateTime:'
                        r'(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})\s+factor:([0-9.]+)')
_RE_TIMER = re.compile(r'GameTimer utcNow:(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}) start:'
                       r'(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}) escape:'
                       r'(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})')
_RE_MAP = re.compile(r'RaidId:([^,]+),.*Locations:([^\r\n]+)')
_RE_PLAN = re.compile(r'Init Boss wave:(\w+) ShallSpawn:(True|False)\b(?: BossChance:(\d+))?')
_RE_ROLE = re.compile(r'\brole:(\w+)\b')
_RE_POS = re.compile(r'\bpos:\(([^)]+)\)')
_RE_PROFILE = re.compile(r'\bprofileId:(\w+)')
_RE_ID = re.compile(r'\bid:(\w+)')
_RE_LOCAL = re.compile(r'\bPlayer id:1\s+isAI:False\b.*?\bname:(.*?)\s+Standing:')
_RE_HIT = re.compile(r'\bbotId:(\d+)\b.*?\sfrom:(.+?)\s*$')
_RE_DISPOSE = re.compile(r'\bbot dispose:(\d+)\b')
_RE_DIED = re.compile(r'\bBotDied pos:\(([^)]+)\)')
_RE_ZONE2 = re.compile(r'\bgroupName:(\S+)\s+\[Boss\]\s+botBoss\.Id:(\d+)\s+bossType:(\w+)\b')

_SESSION_RE = re.compile(r'^log_(\d{4}\.\d{2}\.\d{2}_\d{1,2}-\d{2}-\d{2})_')
_LOG_NAME_RE = re.compile(r' (application|aiData|backend|output)_\d+\.log$')


def session_time(path):
    m = _SESSION_RE.match(os.path.basename(path))
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), '%Y.%m.%d_%H-%M-%S')
    except ValueError:
        return None


def _parse_ts(line):
    """解析行首时间戳，失败返回 None。"""
    if len(line) < 23:
        return None
    try:
        return datetime.strptime(line[:23], _TS_FMT)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# 解析单行
# --------------------------------------------------------------------------
def parse_line(line, file_name, line_no, time_only=False):
    kind = ''
    value = ''
    extra = ''
    ident = ''
    bot = ''
    chance = None

    if '|aiData|' in line:
        if 'Init Boss wave:' in line:
            m = _RE_PLAN.search(line)
            if m:
                kind = KIND_PLAN
                value = m.group(1)
                extra = m.group(2)
                if m.group(3):
                    chance = int(m.group(3))
        elif 'Bot activate' in line:
            m = _RE_ROLE.search(line)
            if m:
                kind = KIND_ACTIVE
                value = m.group(1)
                p = _RE_POS.search(line)
                extra = p.group(1) if p else ''
                pr = _RE_PROFILE.search(line)
                bm = _RE_ID.search(line)
                ident = pr.group(1) if pr else (bm.group(1) if bm else '')
                bot = bm.group(1) if bm else ''
        elif 'bot get hit from enemy.' in line:
            m = _RE_HIT.search(line)
            if m:
                kind = KIND_HIT
                bot = m.group(1)
                value = m.group(2).strip()
        elif 'bot dispose:' in line:
            m = _RE_DISPOSE.search(line)
            if m:
                kind = KIND_DISPOSE
                bot = m.group(1)
        elif 'BotDied pos:' in line:
            m = _RE_DIED.search(line)
            if m:
                kind = KIND_DIED
                extra = m.group(1)
        elif 'Group set boss.' in line:
            m = _RE_ZONE2.search(line)
            if m:
                kind = KIND_ZONE
                extra = m.group(1)
                bot = m.group(2)
                value = m.group(3)
        elif 'Add enemy' in line:
            m = re.search(r'groupId:(Zone\w+)\s+\[Boss\]\s+_defWildSpawnType:(\w+)\s+cause:initial\s', line)
            if m:
                kind = KIND_ZONE
                value = m.group(2)
                extra = m.group(1)
        elif 'AIDATA create' in line and re.search(r'\bPlayer id:1\s+isAI:False\b', line):
            m = _RE_LOCAL.search(line)
            if m:
                kind = KIND_LOCAL
                value = m.group(1).strip()
    elif '|application|' in line:
        if 'MatchingCompleted:' in line:
            kind = KIND_MATCH
        elif 'GameStarted:' in line:
            kind = KIND_START
        else:
            m = _RE_MAP.search(line)
            if m:
                kind = KIND_MAP
                extra = m.group(1).strip()
                parts = [x.strip().rstrip(',') for x in m.group(2).split('->')]
                location = ''
                for part in parts:
                    if part:
                        location = part
                value = canonical_map(location)
    elif '|backend|' in line:
        if '---> Request' in line and 'client/match/local/end' in line:
            kind = KIND_END
    elif 'RealDateTime:' in line and 'GameDateTime:' in line:
        m = _RE_GAMEDT.search(line)
        if m:
            try:
                game_time = datetime.strptime(m.group(2), '%m/%d/%Y %H:%M:%S')
            except ValueError:
                return None
            kind = KIND_GAMETIME
            value = game_time.isoformat()
            extra = m.group(3)
    elif 'GameTimer utcNow:' in line:
        m = _RE_TIMER.search(line)
        if m:
            try:
                start = datetime.strptime(m.group(2), '%m/%d/%Y %H:%M:%S')
                end = datetime.strptime(m.group(3), '%m/%d/%Y %H:%M:%S')
            except ValueError:
                return None
            kind = KIND_TIMER
            value = str(max(0.0, (end - start).total_seconds()))

    if not kind:
        return None
    if time_only and kind not in (KIND_GAMETIME, KIND_TIMER):
        return None
    ts = _parse_ts(line)
    if ts is None:
        return None

    ev = _Ev()
    ev.t = ts
    ev.kind = kind
    ev.value = value
    ev.extra = extra
    ev.ident = ident
    ev.bot = bot
    ev.chance = chance
    ev.file = file_name
    ev.line = line_no
    key = '%s|%s|%s|%s|%s|%s|%s' % (ts, kind, value, extra, ident, bot, chance)
    if kind in (KIND_DISPOSE, KIND_DIED):
        key += '|%s|%d' % (file_name, line_no)
    elif kind == KIND_PLAN and value.lower() in ('pmcbear', 'pmcusec'):
        key += '|%s|%d' % (file_name, line_no)
    ev.key = key
    return ev


# --------------------------------------------------------------------------
# 状态
# --------------------------------------------------------------------------
class BossInstance(object):
    __slots__ = ('profile', 'bot', 'pos', 'zone', 'spawned_at', 'died_at', 'death_pos', 'alive')

    def __init__(self):
        self.profile = ''
        self.bot = ''
        self.pos = ''
        self.zone = ''
        self.spawned_at = None
        self.died_at = None
        self.death_pos = ''
        self.alive = True


class BossState(object):
    __slots__ = ('role', 'status', 'at', 'pos', 'zone', 'chance', 'insts', 'prof')

    def __init__(self, role=''):
        self.role = role
        self.status = 'Unknown'
        self.at = None
        self.pos = ''
        self.zone = ''
        self.chance = None
        self.insts = []
        self.prof = set()      # 已记录的 profileId，避免逐个线性查重（大日志下会退化成 O(n²)）

    def add(self, ident, bot, pos, when):
        if ident in self.prof:
            return False
        self.prof.add(ident)
        i = BossInstance()
        i.profile = ident
        i.bot = bot
        i.pos = pos
        i.spawned_at = when
        self.insts.append(i)
        return True


class RaidState(object):
    __slots__ = ('key', 'map', 'raid_id', 'boundary', 'started', 'ended', 'ended_at',
                 'game_time', 'factor', 'duration', 'bosses', 'followers', 'specials',
                 'pmc', 'pmc_prof', 'pmc_plan', 'scav')

    def __init__(self):
        self.key = ''
        self.map = ''
        self.raid_id = ''
        self.boundary = None
        self.started = None
        self.ended = False
        self.ended_at = None
        self.game_time = None
        self.factor = 7.0
        self.duration = None
        self.bosses = {}
        self.followers = {}
        self.specials = {}
        self.pmc = {}       # role -> [inst]
        self.pmc_prof = {}  # role -> 已记录的 profileId 集合
        self.pmc_plan = {}  # role -> 这一局是否排了 PMC 波次（ShallSpawn）
        self.scav = None    # BossState

    def get_boss(self, role):
        st = self.bosses.get(role)
        if st is None:
            st = BossState(role)
            self.bosses[role] = st
        return st

    def iter_instances(self):
        for st in list(self.bosses.values()) + list(self.followers.values()) + list(self.specials.values()):
            for i in st.insts:
                yield st, i
        for lst in self.pmc.values():
            for i in lst:
                yield None, i
        if self.scav:
            for i in self.scav.insts:
                yield self.scav, i


def _instances(raid):
    out = []
    for st in raid.bosses.values():
        out.extend(st.insts)
    for st in raid.followers.values():
        out.extend(st.insts)
    for st in raid.specials.values():
        out.extend(st.insts)
    for lst in raid.pmc.values():
        out.extend(lst)
    if raid.scav:
        out.extend(raid.scav.insts)
    return out


# --------------------------------------------------------------------------
# 监听器
# --------------------------------------------------------------------------
class BossMonitor(object):
    """增量读取日志并维护战局首领状态。线程内使用，无需额外加锁。"""

    def __init__(self, location_to_map_id=None, project_point=None):
        self.location_to_map_id = location_to_map_id or {}
        # project_point(map_id, gx, gy, gz) -> {'x','y','floor'}：
        # 把游戏世界坐标换成地图像素坐标（由 app.py 用每张图的标定参数提供）
        self.project_point = project_point
        self.reset()
        self.session = ''
        self.diagnostic = '等待日志'
        self.has_ai_data = False
        self.latest_ai_at = None
        self.dirty = False
        self.last_rebuild = 0.0
        self._cursors = {}
        self._events = []
        self._seen = set()

    # ---------- 生命周期 ----------
    def reset(self):
        self._cursors = {}
        self._events = []
        self._seen = set()
        self._unmatched = []      # 含 boss 但没识别出来的日志行（排查日志格式变化用）
        self.raids = []
        self.has_ai_data = False
        self.latest_ai_at = None
        self.dirty = False
        self.last_rebuild = 0.0

    @property
    def current(self):
        return self.raids[-1] if self.raids else None

    def _project(self, map_id, raw_pos):
        """世界坐标 → 地图像素坐标 + 楼层；没有标定数据时返回 None。"""
        if not self.project_point or not map_id:
            return None
        p = parse_game_pos(raw_pos)
        if p is None:
            return None
        try:
            return self.project_point(map_id, p[0], p[1], p[2])
        except Exception:
            return None

    # ---------- 轮询 ----------
    def poll(self, log_dir, budget=2 * 1024 * 1024):
        """读一次日志（有字节上限），必要时重建状态。返回是否发生变化。"""
        if not log_dir or not os.path.isdir(log_dir):
            self.diagnostic = '日志目录未设置或不存在'
            return False
        try:
            sessions = [d for d in os.listdir(log_dir)
                        if os.path.isdir(os.path.join(log_dir, d)) and session_time(d)]
        except OSError:
            self.diagnostic = '无法读取日志目录'
            return False
        if not sessions:
            self.diagnostic = '等待游戏生成日志'
            return False
        latest = max(sessions, key=lambda d: session_time(d))
        if latest != self.session:
            self.reset()
            self.session = latest

        session_dir = os.path.join(log_dir, latest)
        try:
            names = os.listdir(session_dir)
        except OSError:
            self.diagnostic = '无法读取日志会话'
            return False
        files = []
        for n in names:
            m = _LOG_NAME_RE.search(n)
            if m:
                files.append((os.path.join(session_dir, n), m.group(1)))
        if not files:
            self.diagnostic = '等待游戏日志'
            return False
        has_canonical_ai = any(k == 'aiData' for _, k in files)
        has_canonical_app = any(k == 'application' for _, k in files)

        # 文件被截断 / 重新创建 → 全量重来
        for path, _ in files:
            cur = self._cursors.get(path)
            if cur is None:
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            if st.st_size < cur['offset'] or st.st_ctime != cur['ctime']:
                self.reset()
                self.session = latest
                break

        files.sort(key=lambda x: x[0].lower())
        changed = False
        for path, kind in files:
            if budget <= 0:
                break
            time_only = has_canonical_ai and has_canonical_app and kind == 'output'
            used, got = self._read_file(path, kind, time_only, budget)
            budget -= used
            changed = changed or got

        if changed or not self.raids:
            self.dirty = True
        if self.dirty and (changed or time.time() - self.last_rebuild > 1.0):
            self.raids = self._rebuild()
            self.dirty = False
            self.last_rebuild = time.time()
            self._trim_events()

        pending = 0
        for path, _ in files:
            cur = self._cursors.get(path)
            if cur:
                try:
                    pending += max(0, os.path.getsize(path) - cur['offset'])
                except OSError:
                    pass
        if pending > 0:
            self.diagnostic = '正在载入历史日志…'
        elif self.has_ai_data:
            self.diagnostic = '日志已连接 · 已检测到详细 AI 记录'
        else:
            self.diagnostic = '等待详细 AI 日志'
        return changed

    def _trim_events(self, limit=120000, keep_raids=3):
        """超长会话保护：只保留最近几场战局的事件，避免重建耗时无限增长。

        只影响历史战局（界面只展示当前/最近一局），当前战局的事件不会被动到。
        """
        if len(self._events) <= limit or len(self.raids) <= keep_raids:
            return
        cutoff = self.raids[-keep_raids].boundary
        if cutoff is None:
            return
        self._events = [e for e in self._events if e.t >= cutoff]
        self._seen = {e.key for e in self._events}

    def _read_file(self, path, kind, time_only, budget):
        cur = self._cursors.get(path)
        if cur is None:
            try:
                st = os.stat(path)
            except OSError:
                return 0, False
            cur = {'offset': 0, 'line': 0, 'tail': b'', 'ctime': st.st_ctime}
            self._cursors[path] = cur
        used = 0
        got = False
        try:
            f = open(path, 'rb')
        except OSError:
            return 0, False
        try:
            f.seek(cur['offset'])
            data = f.read(min(budget, 512 * 1024))
            while data:
                used += len(data)
                cur['offset'] += len(data)
                blob = cur['tail'] + data
                parts = blob.split(b'\n')
                cur['tail'] = parts.pop() if parts else b''
                base = os.path.basename(path)
                for raw in parts:
                    cur['line'] += 1
                    if not raw:
                        continue
                    try:
                        line = raw.decode('utf-8', 'replace').rstrip('\r')
                    except Exception:
                        continue
                    if ('|aiData|' in line and ('Init Boss wave:' in line or 'Bot activate' in line
                                                or 'BotDied' in line or 'bot dispose' in line
                                                or 'Group set boss' in line or 'Add enemy' in line
                                                or 'bot get hit' in line)):
                        self.has_ai_data = True
                        ts = _parse_ts(line)
                        if ts and (self.latest_ai_at is None or ts > self.latest_ai_at):
                            self.latest_ai_at = ts
                    ev = parse_line(line, base, cur['line'], time_only)
                    if ev is not None and ev.key not in self._seen:
                        self._seen.add(ev.key)
                        self._events.append(ev)
                        got = True
                    elif ev is None and 'boss' in line.lower():
                        snippet = line[24:190] if len(line) > 24 else line[:190]
                        if snippet not in self._unmatched and len(self._unmatched) < 8:
                            self._unmatched.append(snippet)
                            self.dirty = True
                if used >= budget:
                    break
                data = f.read(min(budget - used, 512 * 1024))
        finally:
            try:
                f.close()
            except Exception:
                pass
        if len(cur['tail']) > 2_000_000:
            cur['tail'] = b''
        return used, got

    # ---------- 重建 ----------
    def _rebuild(self):
        raids = []
        cur = RaidState()
        cur.key = 'init'
        raids.append(cur)
        pending_death = {}
        active_profiles = {}
        last_hit = {}
        local_player = ''

        def order_key(e):
            pri = 0 if e.kind == KIND_MATCH else (1 if e.kind == KIND_MAP else 2)
            return (e.t, pri, e.file.lower(), e.line)

        events = sorted(self._events, key=order_key)

        def new_raid(boundary, key):
            r = RaidState()
            r.boundary = boundary
            r.key = key
            raids.append(r)
            return r

        for ev in events:
            k = ev.kind
            if k == KIND_MATCH:
                cur.ended = True
                cur.ended_at = ev.t
                pending_death.clear()
                active_profiles.clear()
                last_hit.clear()
                local_player = ''
                cur = new_raid(ev.t, '%s|%s' % (self.session, ev.t))
                continue
            if not raids:
                cur = new_raid(ev.t, '%s|%s' % (self.session, ev.t))

            if k == KIND_GAMETIME:
                if not cur.ended and cur.game_time is None:
                    try:
                        cur.game_time = datetime.fromisoformat(ev.value)
                    except ValueError:
                        pass
                    try:
                        factor = float(ev.extra)
                        if factor > 0:
                            cur.factor = factor
                    except (TypeError, ValueError):
                        pass
                continue
            if k == KIND_TIMER:
                if not cur.ended and cur.duration is None:
                    try:
                        cur.duration = timedelta(seconds=float(ev.value))
                    except (TypeError, ValueError):
                        pass
                continue
            if k == KIND_MAP:
                raid_changed = bool(cur.raid_id) and cur.raid_id.lower() != ev.extra.lower()
                map_changed = bool(cur.map) and bool(ev.value) and cur.map.lower() != ev.value.lower()
                if raid_changed or map_changed:
                    cur.ended = True
                    cur.ended_at = ev.t
                    pending_death.clear()
                    active_profiles.clear()
                    last_hit.clear()
                    local_player = ''
                    key = ('%s|%s|%s|%s' % (self.session, ev.extra, ev.value, ev.t)
                           if (map_changed and not raid_changed)
                           else '%s|%s' % (self.session, ev.extra))
                    cur = new_raid(ev.t, key)
                elif not cur.raid_id:
                    cur.key = '%s|%s' % (self.session, ev.extra)
                cur.map = ev.value
                cur.raid_id = ev.extra
                continue
            if k == KIND_START:
                cur.started = ev.t
                continue
            if k == KIND_END:
                cur.ended = True
                cur.ended_at = ev.t
                pending_death.clear()
                active_profiles.clear()
                last_hit.clear()
                local_player = ''
                continue
            if k == KIND_LOCAL:
                if not cur.ended:
                    local_player = ev.value
                continue
            if k == KIND_HIT:
                if not cur.ended and ev.bot:
                    last_hit[ev.bot] = ev.value
                continue
            if k == KIND_ACTIVE:
                if not cur.ended and ev.bot:
                    active_profiles[ev.bot] = ev.ident or ev.t.isoformat()
                    last_hit.pop(ev.bot, None)
            if k == KIND_DISPOSE:
                if not cur.ended:
                    pending_death[ev.file] = ev
                continue
            if k == KIND_DIED:
                if not cur.ended:
                    dispose = pending_death.pop(ev.file, None)
                    if (dispose is not None and ev.t >= dispose.t
                            and (ev.t - dispose.t).total_seconds() <= 1
                            and ev.line > dispose.line and ev.line - dispose.line <= 64):
                        last_hit.pop(dispose.bot, None)
                        matches = [i for i in _instances(cur)
                                   if i.bot == dispose.bot and i.spawned_at is not None
                                   and i.spawned_at <= dispose.t
                                   and active_profiles.get(i.bot) == i.profile]
                        matches.sort(key=lambda i: i.spawned_at, reverse=True)
                        if matches and (len(matches) == 1 or
                                        matches[0].spawned_at > matches[1].spawned_at):
                            inst = matches[0]
                            if inst.died_at is None:
                                inst.died_at = ev.t
                                inst.death_pos = ev.extra
                                inst.alive = False
                continue

            role = ev.value
            lrole = role.lower()
            if lrole in ('pmcbear', 'pmcusec'):
                if not cur.ended:
                    if k == KIND_PLAN:
                        # 这一局到底排没排 PMC 波次（没排的话数量必然是 0）
                        cur.pmc_plan[role] = (ev.extra == 'True')
                    elif k == KIND_ACTIVE:
                        lst = cur.pmc.setdefault(role, [])
                        prof = cur.pmc_prof.setdefault(role, set())
                        ident = ev.ident or ev.t.isoformat()
                        if ident not in prof:
                            prof.add(ident)
                            i = BossInstance()
                            i.profile = ident
                            i.bot = ev.bot
                            i.pos = ev.extra
                            i.spawned_at = ev.t
                            lst.append(i)
                continue
            if lrole in ('assault', 'assaultgroup'):
                if not cur.ended and k == KIND_ACTIVE:
                    if cur.scav is None:
                        cur.scav = BossState('assault')
                    cur.scav.status = 'Confirmed'
                    cur.scav.at = cur.scav.at or ev.t
                    cur.scav.pos = cur.scav.pos or ev.extra
                    ident = ev.ident or ev.t.isoformat()
                    cur.scav.add(ident, ev.bot, ev.extra, ev.t)
                continue
            if lrole in ('infectedscreamer', 'infectedtagilla'):
                if not cur.ended:
                    st = cur.specials.get(role)
                    if st is None:
                        st = BossState(role)
                        cur.specials[role] = st
                    if k == KIND_PLAN and lrole == 'infectedtagilla':
                        st.chance = ev.chance
                        if st.status != 'Confirmed':
                            st.status = 'Planned' if ev.extra == 'True' else 'NotPlanned'
                            st.at = ev.t
                    elif k == KIND_ACTIVE:
                        st.status = 'Confirmed'
                        st.at = st.at or ev.t
                        st.pos = st.pos or ev.extra
                        ident = ev.ident or ev.t.isoformat()
                        st.add(ident, ev.bot, ev.extra, ev.t)
                continue
            if lrole in ('exusec', 'exusecfree', 'pmcbot', 'shooterbtr',
                         'pmcbotblackdiv', 'pmcbotblackdivseason'):
                if not cur.ended and k in (KIND_PLAN, KIND_ACTIVE):
                    if lrole in ('exusec', 'exusecfree'):
                        role2 = 'exUsec'
                    elif lrole == 'pmcbot':
                        role2 = 'pmcBot'
                    elif lrole == 'shooterbtr':
                        role2 = 'shooterBTR'
                    elif lrole == 'pmcbotblackdiv':
                        role2 = 'pmcBotBlackDiv'
                    else:
                        role2 = 'pmcBotBlackDivSeason'
                    st = cur.specials.get(role2)
                    if st is None:
                        st = BossState(role2)
                        cur.specials[role2] = st
                    if k == KIND_PLAN:
                        # 波次排上了但还没激活：显示“计划刷新”（红色），
                        # 否则进图前这几类 AI 会一直是灰的，看不出本图会不会有。
                        st.chance = ev.chance if ev.chance is not None else st.chance
                        if st.status != 'Confirmed':
                            st.status = 'Planned' if ev.extra == 'True' else 'NotPlanned'
                            st.at = ev.t
                        continue
                    st.status = 'Confirmed'
                    st.at = st.at or ev.t
                    st.pos = ev.extra or st.pos
                    ident = ev.ident or ev.t.isoformat()
                    st.add(ident, ev.bot, ev.extra, ev.t)
                continue
            parent = _follower_parent(role)
            if parent and role.lower().startswith('follower'):
                if not cur.ended and k == KIND_ACTIVE:
                    st = cur.followers.get(role)
                    if st is None:
                        st = BossState(role)
                        cur.followers[role] = st
                    st.status = 'Confirmed'
                    st.at = st.at or ev.t
                    st.pos = ev.extra or st.pos
                    ident = ev.ident or ev.t.isoformat()
                    st.add(ident, ev.bot, ev.extra, ev.t)
                continue
            if not _is_boss(role) or cur.ended:
                continue
            if k == KIND_PLAN:
                roles = (['bossKnight', 'followerBigPipe', 'followerBirdEye']
                         if lrole == 'bossknight' else [role])
                for r in roles:
                    st = cur.get_boss(r)
                    if st.status != 'Confirmed':
                        st.status = 'Planned' if ev.extra == 'True' else 'NotPlanned'
                        st.at = ev.t
                        st.chance = ev.chance
                continue
            st = cur.get_boss(role)
            if k == KIND_ACTIVE:
                if st.status != 'Confirmed':
                    st.at = ev.t
                    st.pos = ev.extra
                st.status = 'Confirmed'
                ident = ev.ident or ev.t.isoformat()
                st.add(ident, ev.bot, ev.extra, ev.t)

        # ---- 收尾：收尸状态、区域、邪教徒时间窗 ----
        zone_by_role = {}
        for e in events:
            if e.kind == KIND_ZONE:
                zone_by_role.setdefault(e.value.lower(), []).append(e)
        boundaries = [r.boundary for r in raids if r.boundary is not None]
        for raid in raids:
            priest = raid.bosses.get('sectantPriest')
            if (raid.game_time is not None and priest is not None
                    and priest.status == 'Planned'
                    and not _cultist_window_ok(raid.game_time, raid.factor, raid.duration)):
                priest.status = 'NotPlanned'
            if raid.ended:
                for _, inst in raid.iter_instances():
                    if inst.died_at is None:
                        inst.alive = False
            start = raid.boundary
            end = None
            for b in boundaries:
                if start is not None and b > start and (end is None or b < end):
                    end = b
            for st in list(raid.bosses.values()) + list(raid.followers.values()) + list(raid.specials.values()):
                if not st.insts and st.at is None:
                    continue
                zones = []
                target_ids = {i.bot for i in st.insts if i.bot}
                for e in zone_by_role.get(st.role.lower(), ()):
                    if start is not None and e.t < start:
                        continue
                    if end is not None and e.t >= end:
                        continue
                    if e.bot:
                        if e.bot not in target_ids:
                            continue
                    elif st.at is None or abs((e.t - st.at).total_seconds()) > 2:
                        continue
                    if e.extra not in zones:
                        zones.append(e.extra)
                st.zone = zones[0] if len(zones) == 1 else ''
                for inst in st.insts:
                    if not inst.bot:
                        continue
                    iz = []
                    for e in zone_by_role.get(st.role.lower(), ()):
                        if e.bot != inst.bot:
                            continue
                        if start is not None and e.t < start:
                            continue
                        if end is not None and e.t >= end:
                            continue
                        if e.extra not in iz:
                            iz.append(e.extra)
                    inst.zone = iz[0] if len(iz) == 1 else ''
        return raids

    # ---------- 对外摘要 ----------
    def summary(self):
        """给前端 / 小地图使用的紧凑状态。"""
        raid = self.current
        out = {
            'ok': True,
            'session': self.session,
            'diagnostic': self.diagnostic,
            'has_ai_data': self.has_ai_data,
            'in_raid': False,
            'map': '',
            'map_id': '',
            'raid_started_at': None,
            'bosses': [],
            'boss_points': [],
            'pmc': {'total': 0, 'usec': 0, 'bear': 0, 'planned': [], 'points': []},
            'ai_log_time': self.latest_ai_at.strftime('%H:%M:%S') if self.latest_ai_at else None,
            'unmatched': list(self._unmatched),
        }
        if raid is None:
            return out
        out['map'] = raid.map or ''
        map_id = self.location_to_map_id.get((raid.map or '').lower(), '')
        out['map_id'] = map_id
        out['in_raid'] = bool(raid.started and not raid.ended)
        out['raid_ended'] = bool(raid.ended)
        if raid.started:
            out['raid_started_at'] = raid.started.strftime('%H:%M:%S')
        roles = []
        if raid.map:
            loc = canonical_map(raid.map)
            roles.extend(DEFAULT_BOSSES.get(loc, []))
            roles.extend(MAP_SPECIAL_AI.get(loc, []))
        for st in raid.bosses.values():
            if st.role not in roles:
                roles.append(st.role)
        for st in raid.specials.values():
            # 日志里真的出现过的特殊 AI（游荡者/掠夺者/BTR…）也要列出来
            if st.role not in roles:
                roles.append(st.role)
        seen = set()
        for role in roles:
            if role in seen:
                continue
            seen.add(role)
            st = raid.bosses.get(role) or raid.specials.get(role)
            if st is None and _follower_parent(role):
                st = raid.followers.get(role)
            alive = dead = 0
            zone = ''
            killed_at = None
            if st is not None:
                zone = st.zone
                for i in st.insts:
                    if i.died_at is None:
                        alive += 1
                    else:
                        dead += 1
                        if killed_at is None:
                            killed_at = i.died_at.strftime('%H:%M:%S')
            if st is None or st.status == 'Unknown':
                state = 'unknown'
            elif st.status == 'Confirmed':
                state = 'spawned'
            elif st.status == 'Planned':
                state = 'planned'
            else:
                state = 'not_planned'
            # 活着个体的刷新位置（世界坐标 → 地图像素坐标），用于在地图上打点
            points = []
            if st is not None and alive > 0 and out['in_raid']:
                seen_pts = set()
                for inst in st.insts:
                    if inst.died_at is not None:
                        continue
                    pt = self._project(map_id, inst.pos)
                    if pt is None:
                        continue
                    key = (round(pt['x'] / 3.0), round(pt['y'] / 3.0),
                           str(pt.get('floor') or ''))
                    if key in seen_pts:
                        continue
                    seen_pts.add(key)
                    points.append({'x': pt['x'], 'y': pt['y'],
                                   'floor': str(pt.get('floor') or '')})
                    if len(points) >= 24:
                        break
                for p in points:
                    out['boss_points'].append({
                        'role': role,
                        'name': boss_display_name(role),
                        'short': BOSS_SHORT.get(role, role),
                        'boss_id': ROLE_BOSS_ID.get(role, ''),
                        'x': p['x'], 'y': p['y'], 'floor': p['floor'],
                    })
            out['bosses'].append({
                'role': role,
                'name': boss_display_name(role),
                'state': state,
                'count': alive + dead,
                'alive': alive,
                'dead': dead,
                'zone': zone,
                'chance': st.chance if st else None,
                'killed_at': killed_at,
                'follower': bool(_follower_parent(role)),
                'short': BOSS_SHORT.get(role, role),
                'boss_id': ROLE_BOSS_ID.get(role, ''),
                'points': points,
                'special': role in ('exUsec', 'pmcBot', 'infectedScreamer', 'infectedTagilla',
                                    'shooterBTR', 'pmcBotBlackDiv', 'pmcBotBlackDivSeason'),
            })

        # AI PMC（日志里以 pmcUSEC / pmcBEAR 记录的 PMC 机器人）
        pmc = {'total': 0, 'usec': 0, 'bear': 0, 'planned': [], 'points': []}
        for role, lst in (raid.pmc or {}).items():
            n = len(lst)
            pmc['usec' if 'usec' in role.lower() else 'bear'] += n
            pmc['total'] += n
            if out['in_raid']:
                for inst in lst:
                    pt = self._project(map_id, inst.pos)
                    if pt is not None:
                        pmc['points'].append({'x': pt['x'], 'y': pt['y'],
                                              'floor': str(pt.get('floor') or '')})
        for role, shall in (raid.pmc_plan or {}).items():
            if shall:
                pmc['planned'].append(role)
        out['pmc'] = pmc
        return out


def _cultist_window_ok(game_time, factor, duration):
    """邪教徒只在 22:00-07:00 活动；白天开局的战局按剩余游戏时间判断。"""
    t = game_time.time()
    start = datetime(2000, 1, 1, 22, 0, 0).time()
    end = datetime(2000, 1, 1, 7, 0, 0).time()
    if t >= start or t < end:
        return True
    if duration is None or not factor or factor <= 0:
        return False
    try:
        game_span = timedelta(seconds=duration.total_seconds() * factor)
    except (TypeError, ValueError, OverflowError):
        return False
    day = timedelta(hours=24)
    until_night = (datetime.combine(datetime(2000, 1, 2), start)
                   - datetime.combine(datetime(2000, 1, 1), t))
    if until_night < timedelta(0):
        until_night += day
    return game_span >= until_night


# --------------------------------------------------------------------------
# boss_data.json 的 boss_id → 日志里的 role
# --------------------------------------------------------------------------
BOSS_ID_ROLES = {
    '657f8b05f4c82973640b2348': ['bossTagilla'],                      # Tagilla
    '65764fae2bc38ef78e07648d': ['sectantPriest'],                    # 邪教徒祭司
    '65764e1e2bc38ef78e076489': ['bossKnight', 'followerBigPipe',
                                 'followerBirdEye'],                  # Knight 三人组
    '6575d9d8945bf78edd04c42b': ['bossPartisan'],                     # Partisan
    '6570e479a6560e4ee50c2b02': ['bossBully'],                        # Reshala
    '6570e5100b57c03ec90b970a': ['bossKojaniy'],                      # Shturman
    '6575d9cf0546f8b1de093df2': ['bossZryachiy'],                     # Zryachiy
    '6575d9b8945bf78edd04c427': ['exUsec'],                           # 游荡者
    '6570e59b0b57c03ec90b970e': ['bossSanitar'],                      # Sanitar
    '6575dd94945bf78edd04c43c': ['pmcBot', 'exUsec'],                 # 俄军（港口守卫）
    '6570e5674cc0d2ab1e05edbb': ['bossGluhar'],                       # Glukhar
    '6575d9c40546f8b1de093dee': ['pmcBot'],                           # 掠夺者
    '657f8a8d7db258e5600fe33d': ['bossKilla'],                        # Killa
    '6576500f526e320fbe03577f': ['bossBoar'],                         # Kaban
    '6576504b526e320fbe035783': ['bossKolontay'],                     # Kollontay
    '6575dd800546f8b1de093df6': ['bossWedge'],                        # The Wedge
    '6575dd6e9d3a0ddf660b9047': ['pmcBotBlackDiv', 'pmcBotBlackDivSeason'],  # 黑色军团
    '6575da159e27f4a85e081131': [],                                   # Shadow of Tagilla（暂不支持）
}


# role -> boss_data.json 里的 boss_id（弹窗用）
ROLE_BOSS_ID = {}
for _bid, _roles in BOSS_ID_ROLES.items():
    for _r in _roles:
        ROLE_BOSS_ID.setdefault(_r, _bid)


def live_for_roles(boss_summary, roles):
    """把日志里的 role 状态汇总成一条「刷没刷」结论，供弹窗展示。"""
    if not roles:
        return None
    summary = boss_summary or {}
    bosses = summary.get('bosses') or []
    hits = [b for b in bosses if b.get('role') in roles]
    base = {
        'alive': 0, 'dead': 0, 'zone': '', 'chance': None,
        'in_raid': bool(summary.get('in_raid')),
        'diagnostic': summary.get('diagnostic') or '',
        'has_ai_data': bool(summary.get('has_ai_data')),
        'points': [p for b in hits for p in (b.get('points') or [])],
        'parts': [{'name': b.get('name'), 'state': b.get('state'),
                   'alive': b.get('alive'), 'dead': b.get('dead')} for b in hits],
    }
    if not summary.get('ok'):
        base.update(state='unknown', text='首领监听未启动')
        return base
    if not base['has_ai_data']:
        base.update(state='unknown', text='未检测到 AI 详细日志')
        return base
    if not hits:
        base.update(state='unknown', text='暂无判定')
        return base
    spawned = [b for b in hits if b['state'] == 'spawned']
    planned = [b for b in hits if b['state'] == 'planned']
    not_planned = [b for b in hits if b['state'] == 'not_planned']
    alive = sum(b.get('alive') or 0 for b in spawned)
    dead = sum(b.get('dead') or 0 for b in spawned)
    zone = next((b.get('zone') for b in spawned if b.get('zone')), '')
    chance = next((b.get('chance') for b in hits if b.get('chance') is not None), None)
    if spawned:
        if alive == 0 and dead > 0:
            text, state = '已刷新，已全部击杀', 'cleared'
        elif dead > 0:
            text, state = '已刷新（击杀 %d / 存活 %d）' % (dead, alive), 'spawned'
        else:
            text, state = '已刷新', 'spawned'
    elif planned:
        text, state = '计划刷新，尚未检测到激活', 'planned'
    elif not_planned:
        text, state = '本局未刷新', 'not_planned'
    else:
        text, state = '暂无判定', 'unknown'
    base.update(state=state, text=text, alive=alive, dead=dead, zone=zone, chance=chance)
    return base


# --------------------------------------------------------------------------
# Logging.config：AI 详细日志开关
# --------------------------------------------------------------------------
LOG_BACKUP_SUFFIX = '.tmap_backup'


def game_root_from_log_dir(log_dir):
    """Logs 目录的上一级就是游戏根目录（EscapeFromTarkov.exe 所在处）。"""
    if not log_dir:
        return ''
    p = os.path.normpath(log_dir)
    for _ in range(2):
        if os.path.isfile(os.path.join(p, 'EscapeFromTarkov.exe')):
            return p
        p = os.path.dirname(p)
        if not p:
            break
    return ''


def logging_state(log_dir):
    root = game_root_from_log_dir(log_dir)
    if not root:
        return {'game_root': '', 'found': False, 'ai_trace': False,
                'backup': False, 'message': '未找到游戏安装目录'}
    cfg = os.path.join(root, 'Logging.config')
    if not os.path.isfile(cfg):
        return {'game_root': root, 'found': False, 'ai_trace': False,
                'backup': False, 'message': '未找到 Logging.config'}
    try:
        data = json.loads(open(cfg, 'r', encoding='utf-8-sig').read())
    except Exception as exc:
        return {'game_root': root, 'found': True, 'ai_trace': False,
                'backup': os.path.isfile(cfg + LOG_BACKUP_SUFFIX),
                'message': '读取 Logging.config 失败：%s' % exc}
    level = None
    for rule in data.get('rules') or []:
        if rule.get('fileName') == 'aiData':
            level = rule.get('minLevel')
            break
    return {
        'game_root': root,
        'found': True,
        'ai_trace': (level == 'Trace'),
        'ai_level': level,
        'backup': os.path.isfile(cfg + LOG_BACKUP_SUFFIX),
        'message': '已开启 AI 详细日志' if level == 'Trace' else '未开启 AI 详细日志（需要 Trace）',
    }


def enable_ai_trace(log_dir):
    """把 aiData 的日志等级改成 Trace，首次修改前备份原文件。"""
    root = game_root_from_log_dir(log_dir)
    if not root:
        return {'ok': False, 'message': '未找到游戏安装目录'}
    cfg = os.path.join(root, 'Logging.config')
    backup = cfg + LOG_BACKUP_SUFFIX
    try:
        raw = open(cfg, 'r', encoding='utf-8-sig').read()
        data = json.loads(raw)
    except Exception as exc:
        return {'ok': False, 'message': '读取 Logging.config 失败：%s' % exc}
    if not os.path.isfile(backup):
        try:
            shutil.copy2(cfg, backup)
        except OSError as exc:
            return {'ok': False, 'message': '备份失败：%s' % exc}
    changed = False
    for rule in data.get('rules') or []:
        if rule.get('fileName') == 'aiData' and rule.get('minLevel') != 'Trace':
            rule['minLevel'] = 'Trace'
            changed = True
    if changed:
        tmp = cfg + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, cfg)
        except OSError as exc:
            return {'ok': False, 'message': '写入失败：%s' % exc}
    return {'ok': True, 'message': '已开启 AI 详细日志，重启游戏后生效',
            'changed': changed, 'backup': backup}


def restore_logging(log_dir):
    root = game_root_from_log_dir(log_dir)
    if not root:
        return {'ok': False, 'message': '未找到游戏安装目录'}
    cfg = os.path.join(root, 'Logging.config')
    backup = cfg + LOG_BACKUP_SUFFIX
    if not os.path.isfile(backup):
        return {'ok': False, 'message': '没有备份可恢复'}
    try:
        shutil.copy2(backup, cfg)
        os.remove(backup)
    except OSError as exc:
        return {'ok': False, 'message': '恢复失败：%s' % exc}
    return {'ok': True, 'message': '已恢复原始日志设置'}


# --------------------------------------------------------------------------
# 后台线程
# --------------------------------------------------------------------------
class BossWatcher(threading.Thread):
    """轮询日志，把摘要写进 AppState。"""

    def __init__(self, state, interval=1.2, map_labels=None, project_point=None):
        super().__init__(daemon=True)
        self.state = state
        self.interval = interval
        self.map_labels = map_labels or {}
        self.monitor = BossMonitor(state.location_to_map_id(), project_point=project_point)
        self.stop_event = threading.Event()
        self._log_state = {}
        self._log_state_at = 0.0

    def _sync_map(self, summary, cfg):
        """日志里的 RaidId/Locations 比 scene preset 更可靠，顺手把地图切过去。"""
        if not cfg.get('auto_map_switch', True):
            return
        if not summary.get('in_raid'):
            return
        map_id = summary.get('map_id') or ''
        if not map_id:
            return
        if self.state.get()['current_map'] == map_id:
            return
        self.state.set_map(map_id, source='logs')
        label = self.map_labels.get(map_id)
        self.state.set_status('log', '日志检测到进入「%s」，已自动切换地图' % (label or map_id))

    def run(self):
        while not self.stop_event.is_set():
            try:
                cfg = self.state.get()['config']
                log_dir = cfg.get('log_dir') or ''
                if cfg.get('boss_monitor', True):
                    self.monitor.poll(log_dir)
                    summary = self.monitor.summary()
                    now = time.time()
                    if now - self._log_state_at > 5:
                        self._log_state = logging_state(log_dir)
                        self._log_state_at = now
                    summary['logging'] = self._log_state
                    self.state.set_boss_state(summary)
                    self._sync_map(summary, cfg)
                else:
                    self.state.set_boss_state({'ok': False, 'diagnostic': 'BOSS 监听已关闭',
                                               'bosses': [], 'in_raid': False,
                                               'map': '', 'map_id': ''})
            except Exception as exc:  # 任何异常都不能让线程死掉
                try:
                    self.state.set_boss_state({'ok': False, 'diagnostic': 'BOSS 监听出错：%s' % exc,
                                               'bosses': [], 'in_raid': False,
                                               'map': '', 'map_id': ''})
                except Exception:
                    pass
            self.stop_event.wait(self.interval)
