# -*- coding: utf-8 -*-
"""生成一份「假日志会话」，用来在没有游戏的情况下验证 BOSS 状态链路。

用法：
    python AItool/make_test_logs.py [输出目录] [场景]

场景：
    customs   海关：Reshala 已刷新（有区域）、Knight 计划刷新、邪教徒未刷新
    factory   工厂：Tagilla 已刷新并已被击杀、邪教徒未刷新
    empty     未开启 AI 详细日志（只有 application/output）

输出目录默认 <仓库>/AItool/_testlogs，里面是一个标准 Logs/log_... 会话。
把软件里的「日志目录」指到该目录的 Logs 上即可看到效果。
"""
import os
import sys
from datetime import datetime, timedelta

TEMPLATE = '%Y-%m-%d %H:%M:%S.%f'

SCENARIOS = {
    'customs': {
        'location': 'bigmap',
        'raid_seconds': 40 * 60,
        'plans': [('bossBully', True, 30), ('bossKnight', True, 20),
                  ('sectantPriest', False, 12), ('bossPartisan', False, 15)],
        'activates': [('bossBully', '225.0, 1.0, -50.0', 'BotZoneDorm'),
                      ('followerBully', '228.0, 1.0, -53.0', 'BotZoneDorm'),
                      ('bossKnight', '300.0, 1.0, 50.0', 'BotZoneBigPipe')],
        'kills': [],
    },
    'factory': {
        'location': 'factory4_night',
        'raid_seconds': 25 * 60,
        'plans': [('bossTagilla', True, 50), ('sectantPriest', False, 15)],
        'activates': [('bossTagilla', '15.0, 1.0, 0.0', 'BotZone')],
        'kills': [('bossTagilla', '14.0, 1.0, 1.0')],
    },
    'empty': None,
}


def _stamp(base, seconds):
    return (base + timedelta(seconds=seconds)).strftime(TEMPLATE)


def build(out_root, scenario='customs', base=None):
    base = base or (datetime.now() - timedelta(minutes=10))
    name = 'log_%s_1.3.5.1_test' % base.strftime('%Y.%m.%d_%H-%M-%S')
    session = os.path.join(out_root, 'Logs', name)
    os.makedirs(session, exist_ok=True)
    tag = name.split('_', 1)[1]

    app_lines = []
    ai_lines = []
    out_lines = []
    be_lines = []
    seq = {'app': 0, 'ai': 0, 'out': 0, 'be': 0}

    def app(t, text):
        seq['app'] += 1
        app_lines.append('%s|1.3.5.1|Debug|application|%s\n' % (_stamp(base, t), text))

    def ai(t, text):
        seq['ai'] += 1
        ai_lines.append('%s|1.3.5.1|Trace|aiData|%s\n' % (_stamp(base, t), text))

    def out(t, text):
        seq['out'] += 1
        out_lines.append('%s|1.3.5.1|Info|output|%s\n' % (_stamp(base, t), text))

    def be(t, text):
        seq['be'] += 1
        be_lines.append('%s|1.3.5.1|Info|backend|%s\n' % (_stamp(base, t), text))

    cfg = SCENARIOS.get(scenario)
    app(0, 'MatchingCompleted:raid')
    if cfg is None:
        out(2, 'RealDateTime:12/01/2026 10:00:00  GameDateTime:12/01/2026 10:00:00  '
               'factor:7 debug:False')
        app(3, 'TRACE-NetworkGameCreate profileStatus:Profileid: 0 Location: bigmap '
               'RaidId:TESTRAID0001, Online:False Locations:bigmap')
        app(4, 'GameStarted:TESTRAID0001')
        out(5, 'GameTimer utcNow:12/01/2026 10:00:05 start:12/01/2026 09:55:00 '
               'escape:12/01/2026 10:35:00')
    else:
        loc = cfg['location']
        out(2, 'RealDateTime:12/01/2026 22:05:00  GameDateTime:12/01/2026 22:05:00  '
               'factor:7 debug:False')
        app(3, 'TRACE-NetworkGameCreate profileStatus:Profileid: 0 Location: %s '
               'RaidId:TESTRAID%04d, Online:False Locations:%s' % (loc, 1, loc))
        app(4, 'GameStarted:TESTRAID0001')
        out(5, 'GameTimer utcNow:12/01/2026 22:05:05 start:12/01/2026 22:00:00 '
               'escape:12/01/2026 22:40:00')
        t = 6
        for role, shall, chance in cfg['plans']:
            ai(t, 'Init Boss wave:%s ShallSpawn:%s BossChance:%d'
               % (role, 'True' if shall else 'False', chance))
            t += 0.1
        # PMC / Scav 噪声，顺便验证不会误判
        ai(t, 'Init Boss wave:pmcUSEC ShallSpawn:True BossChance:60')
        ai(t, 'Init Boss wave:pmcBEAR ShallSpawn:False BossChance:45')
        t += 2
        bot_ids = {}
        nxt = [10]

        def new_bot():
            nxt[0] += 1
            return nxt[0]

        for role, pos, zone in cfg['activates']:
            bid = new_bot()
            bot_ids.setdefault(role, bid)
            ai(t, 'Bot activate role:%s pos:(%s) profileId:%s_%d id:%d'
               % (role, pos, role, bid, bid))
            ai(t, 'Group set boss. groupName:%s [Boss] botBoss.Id:%d bossType:%s'
               % (zone, bid, role))
            t += 1.5
        for role, pos in cfg['kills']:
            bid = bot_ids.get(role, 99)
            ai(t, 'bot dispose:%d' % bid)
            ai(t, 'BotDied pos:(%s)' % pos)
            t += 1.0
        # 之后持续有一些 AI 活动日志，模拟战局进行中
        for k in range(6):
            ai(t + k * 20, 'Bot activate role:assault pos:(1.0, 0.0, 2.0) '
                           'profileId:scav_%d id:%d' % (k, 200 + k))

    with open(os.path.join(session, '%s application_000.log' % tag), 'w', encoding='utf-8') as f:
        f.write(''.join(app_lines))
    with open(os.path.join(session, '%s aiData_000.log' % tag), 'w', encoding='utf-8') as f:
        f.write(''.join(ai_lines))
    with open(os.path.join(session, '%s output_000.log' % tag), 'w', encoding='utf-8') as f:
        f.write(''.join(out_lines))
    with open(os.path.join(session, '%s backend_000.log' % tag), 'w', encoding='utf-8') as f:
        f.write(''.join(be_lines))
    return session


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out_root = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, '_testlogs')
    scenario = sys.argv[2] if len(sys.argv) > 2 else 'customs'
    session = build(out_root, scenario)
    print('已生成：%s' % session)
    print('把软件的「日志目录」设为：%s' % os.path.join(out_root, 'Logs'))


if __name__ == '__main__':
    main()
