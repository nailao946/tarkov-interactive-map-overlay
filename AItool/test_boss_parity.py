# -*- coding: utf-8 -*-
"""BOSS 日志解析回归测试。

把 tarkov-boss 仓库 tests/fixtures 里的真实日志样本喂给 boss_monitor，
逐字段与 expected.json 对比，确保移植后的判定与参考实现一致。

用法：python AItool/test_boss_parity.py
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'Project'))

import boss_monitor as bm  # noqa: E402

FIXTURE_ROOT = os.path.join(ROOT, '..', 'tarkov-boss-main', 'tests', 'fixtures')


def _iso(dt):
    return dt.isoformat() if dt else None


def _same_time(got, exp):
    """参考实现的 expected.json 里时间戳会省略末尾 0，按时间语义比较。"""
    if exp is None:
        return got is None
    if got is None:
        return False
    try:
        from datetime import datetime
        return datetime.fromisoformat(got) == datetime.fromisoformat(exp)
    except ValueError:
        return got == exp


def _compare(case_name, session_dir, expected):
    tmp_root = tempfile.mkdtemp(prefix='tmap_parity_')
    logs = os.path.join(tmp_root, 'Logs')
    os.makedirs(logs, exist_ok=True)
    for name in os.listdir(session_dir):
        shutil.copytree(os.path.join(session_dir, name), os.path.join(logs, name))

    mon = bm.BossMonitor({'bigmap': 'x', 'factory4_day': 'y'})
    for _ in range(40):
        mon.poll(logs)
        if '载入' not in mon.diagnostic:
            break

    raids = mon.raids
    problems = []

    def check(cond, msg):
        if not cond:
            problems.append(msg)

    check(len(raids) == len(expected),
          '战局数量不一致：实现 %d，参考 %d' % (len(raids), len(expected)))

    for i, (got, exp) in enumerate(zip(raids, expected)):
        tag = '战局#%d' % (i + 1)
        check((got.map or '') == (exp.get('Map') or ''),
              '%s Map：%r != %r' % (tag, got.map, exp.get('Map')))
        check(_same_time(_iso(got.started), exp.get('Started')),
              '%s Started：%r != %r' % (tag, _iso(got.started), exp.get('Started')))
        check(bool(got.ended) == bool(exp.get('Ended')),
              '%s Ended：%r != %r' % (tag, got.ended, exp.get('Ended')))
        exp_bosses = exp.get('Bosses') or {}
        for role, eb in exp_bosses.items():
            gb = got.bosses.get(role)
            check(gb is not None, '%s 缺少首领 %s' % (tag, role))
            if gb is None:
                continue
            check(gb.status == eb.get('Status'),
                  '%s %s 状态：%r != %r' % (tag, role, gb.status, eb.get('Status')))
            check(len(gb.insts) == eb.get('Count'),
                  '%s %s 个体数：%d != %d' % (tag, role, len(gb.insts), eb.get('Count')))
            from datetime import datetime
            deaths_got = sorted(datetime.fromisoformat(_iso(x.died_at))
                                for x in gb.insts if x.died_at)
            deaths_exp = sorted(datetime.fromisoformat(x.get('DiedAt'))
                                for x in (eb.get('LifeInstances') or []) if x.get('DiedAt'))
            check(deaths_got == deaths_exp,
                  '%s %s 击杀时间：%r != %r' % (tag, role, deaths_got, deaths_exp))
        # 参考里没有的首领不应凭空出现
        for role in got.bosses:
            if role not in exp_bosses:
                problems.append('%s 多出首领 %s（状态 %s）'
                                % (tag, role, got.bosses[role].status))
        # 特殊 AI 数量
        for role, es in (exp.get('SpecialAis') or {}).items():
            gs = got.specials.get(role)
            check(gs is not None and len(gs.insts) == len(es.get('LifeInstances') or []),
                  '%s 特殊AI %s 数量不一致' % (tag, role))
        # PMC 数量
        for role, ep in (exp.get('Pmcs') or {}).items():
            gp = got.pmc.get(role) or []
            check(len(gp) == ep.get('Count'),
                  '%s PMC %s 数量：%d != %d' % (tag, role, len(gp), ep.get('Count')))
        # Scav 数量
        es = exp.get('Scavs') or {}
        gs = got.scav
        got_scav = len(gs.insts) if gs else 0
        check(got_scav == es.get('Count'),
              '%s Scav 数量：%d != %d' % (tag, got_scav, es.get('Count')))
        # BTR 准备信号
        exp_btr = len(exp.get('BtrReadyAt') or [])
        if exp_btr:
            print('  提示：参考实现记录了 %d 次 BTR 出发信号（本移植仅做首领，不比对）' % exp_btr)

    shutil.rmtree(tmp_root, ignore_errors=True)
    return problems


def main():
    cases = []
    real = os.path.join(FIXTURE_ROOT, 'real-session')
    expected_path = os.path.join(real, 'expected.json')
    if os.path.isfile(expected_path):
        cases.append(('real-session', os.path.join(real, 'Logs'), json.load(
            open(expected_path, encoding='utf-8'))))
    inf = os.path.join(FIXTURE_ROOT, 'infected-tagilla-plan')
    inf_expected = os.path.join(inf, 'expected.json')
    if os.path.isfile(inf_expected):
        cases.append(('infected-tagilla-plan', os.path.join(inf, 'Logs'),
                      json.load(open(inf_expected, encoding='utf-8'))))

    if not cases:
        print('未找到参考样本：%s' % FIXTURE_ROOT)
        return 1

    failed = 0
    for name, logs, expected in cases:
        print('=== %s' % name)
        problems = _compare(name, logs, expected)
        if problems:
            failed += 1
            for p in problems:
                print('  ✗', p)
        else:
            print('  ✓ 全部字段一致')
    print('\n结果：%s' % ('全部通过' if not failed else '%d 个用例失败' % failed))
    return 0 if not failed else 1


if __name__ == '__main__':
    sys.exit(main())
