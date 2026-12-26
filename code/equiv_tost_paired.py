# -*- coding: utf-8 -*-
"""只读：三规模策略差/保留率的等价性检验（按种子配对的 TOST + 差值 95% CI）。

配对口径与 paper 里 pairs_n6.py 一致：同一 seed 视为同一交通实现，
先按 seed 配对再做单样本 t。TOST 用法：H0 |差值| >= Δ，两个单侧检验都拒绝才宣称等价。
"""
import json, math, os

D = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl', 'stage3_npod8_b06_extra.jsonl']


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def ms(x):
    m = sum(x) / len(x)
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.0
    return m, sd


def betainc(a, b, x):
    if x <= 0: return 0.0
    if x >= 1: return 1.0
    lb = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(math.log(x) * a + math.log(1 - x) * b - lb) / a
    f, c, dd = 1.0, 1.0, 0.0
    for i in range(200):
        m = i // 2
        if i == 0:
            num = 1.0
        elif i % 2 == 0:
            num = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m))
        else:
            num = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))
        dd = 1.0 + num * dd
        dd = 1e-30 if abs(dd) < 1e-30 else dd
        dd = 1.0 / dd
        c = 1.0 + num / c
        c = 1e-30 if abs(c) < 1e-30 else c
        f *= c * dd
        if abs(c * dd - 1.0) < 1e-12:
            break
    tail = front * (f - 1.0)
    return tail if x < (a + 1) / (a + b + 2) else 1 - betainc(b, a, 1 - x)


def t_sf(t, df):
    x = df / (df + t * t)
    p = 0.5 * betainc(0.5 * df, 0.5, x)
    return p if t > 0 else 1 - p


def t_cdf(t, df):
    return 1 - t_sf(t, df)


def t_ppf(p, df):
    lo, hi = -60.0, 60.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


recs = []
for f in FILES:
    p = os.path.join(D, f)
    if not os.path.exists(p):
        continue
    for line in open(p, encoding='utf-8'):
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        r.setdefault('scale', {})
        r['scale'].setdefault('degrade', 0.8)
        recs.append(r)

H = {}
for r in recs:
    k = knee(r['healthy'])
    if k is not None:
        H[(r['scale']['nPod'], round(r['beta'], 3), r['seed'])] = k

BETA, DEG = 0.6, 0.8
GAP, ROBL = {}, {}
for r in recs:
    s = r['scale']
    if abs(r['beta'] - BETA) > 1e-9 or abs(s.get('degrade', 0.8) - DEG) > 1e-9:
        continue
    h = knee(r['healthy']) or H.get((s['nPod'], round(BETA, 3), r['seed']))
    o = knee((r.get('degraded') or {}).get('oblivious'))
    a = knee((r.get('degraded') or {}).get('adaptive'))
    # The policy gap (a - o) / o does not depend on the healthy knee; a seed
    # whose healthy knee lies above the grid still has valid degraded knees.
    if None in (o, a):
        continue
    GAP.setdefault(s['nPod'], {})[r['seed']] = (a - o) / o * 100
    if h is not None:
        ROBL.setdefault(s['nPod'], {})[r['seed']] = o / h

print('=' * 80)
print('逐规模样本（β=0.60, d=0.8, 逐种子配对）')
print('=' * 80)
for n in sorted(GAP):
    v = list(GAP[n].values())
    print('  %2d 台 (nPod=%d): n=%d  gap = %.2f ± %.2f %%   seeds=%s'
          % (n * 4, n, len(v), ms(v)[0], ms(v)[1], sorted(GAP[n])))


def paired(x, y):
    keys = sorted(set(x) & set(y))
    d = [x[k] - y[k] for k in keys]
    m, sd = ms(d)
    n = len(d)
    se = sd / math.sqrt(n)
    return m, se, n - 1, n, keys


def report(label, x, y, margins):
    diff, se, df, n, keys = paired(x, y)
    tcrit = t_ppf(0.975, df)
    lo, hi = diff - tcrit * se, diff + tcrit * se
    tstat = diff / se if se else float('inf')
    p_two = 2 * min(t_cdf(tstat, df), t_sf(tstat, df))
    print('\n%s  (配对 n=%d, seeds=%s)' % (label, n, keys))
    print('  差值 = %+.2f, se = %.3f, 95%% CI = [%+.2f, %+.2f], 配对 t 双侧 p = %.3f'
          % (diff, se, lo, hi, p_two))
    for m in margins:
        p1 = t_cdf((diff - m) / se, df) if se else (0.0 if diff - m < 0 else 1.0)
        p2 = t_sf((diff + m) / se, df) if se else (0.0 if diff + m > 0 else 1.0)
        p = max(p1, p2)
        print('    TOST Δ = ±%g: p = %.4f  → %s' % (m, p, '等价成立' if p < 0.05 else '不能宣称等价'))


report('gap 8 台 vs 16 台', GAP[2], GAP[4], (2, 3, 4, 5, 6))
report('gap 16 台 vs 32 台', GAP[4], GAP[8], (2, 3, 4, 5, 6))
report('r_obl 8 台 vs 16 台', ROBL[2], ROBL[4], (0.02, 0.03, 0.04, 0.05))
report('r_obl 16 台 vs 32 台', ROBL[4], ROBL[8], (0.02, 0.03, 0.04, 0.05))