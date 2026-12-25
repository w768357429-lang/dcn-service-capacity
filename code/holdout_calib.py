# -*- coding: utf-8 -*-
"""只读：留出式标定检验（8 台标定 → 盲测 16/32 台）。

标定集 = 8 台（nPod=2, d=0.8）：
  u_L  = 每种子 ρ_h(1−β)/β 在 β=0.50/0.55 上的池化均值
  u_C  = ρ_h(β=0.60)
  δ    = 实测 f 与名义 f 的差（obl: d；ada: (P−k+kd)/P）
预测（对 16/32 台任意 β、任意 d）：
  f = f_nominal(d) + δ
  β_eff = u_C/(u_C+u_L)；onset(f) = f u_C/(f u_C+u_L)
  r(β) = 1                      β < onset
       = f·(u_C/u_L)·(1−β)/β    onset ≤ β < β_eff
       = f                      β ≥ β_eff
两种用法：
  A：u_C 固定用 8 台值（"跨规模不重标定"）
  B：u_C 用该规模健康扫描重测一次（"每个规模标一个数"）
"""
import json, math, os

D = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl', 'stage3_npod8_b06_extra.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl', 'stage3_trim_npod4_b052.jsonl',
         'stage3_trim_npod4_b054.jsonl', 'stage3_trim_npod4_b056.jsonl',
         'stage3_d06redo.jsonl',
         # 32 台补 β 点与修复批（2026-12-18 收尾）
         'stage3_npod8_beta050_extra.jsonl', 'stage3_npod8_beta055_extra.jsonl',
         'stage3_npod8_beta052_extra.jsonl', 'stage3_npod8_beta052_fix.jsonl',
         'stage3_npod8_beta054_extra.jsonl', 'stage3_npod8_beta054_low.jsonl',
         'stage3_npod8_beta056_extra.jsonl', 'stage3_npod8_beta056_low.jsonl']
P, K = 8, 1
SUPERSEDED = {('stage3_degrade_npod4.jsonl', 0.6)}   # d=0.6 旧行被 stage3_d06redo.jsonl 取代


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def ms(x):
    m = sum(x) / len(x)
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.0
    return m, sd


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
        if (f, round(r['scale']['degrade'], 3)) in SUPERSEDED:
            continue
        r['_file'] = f
        recs.append(r)

# 去重：β=0.54/0.56 的 *_low 修复批与 *_extra 主批同种子重叠，保留主批健康拐点、清掉被取代的降级面
LOWKEYS = {(r['scale']['nPod'], round(r['beta'], 3), r['seed'])
           for r in recs if '_low' in r['_file']}
for r in recs:
    if '_extra' in r['_file'] and (r['scale']['nPod'], round(r['beta'], 3), r['seed']) in LOWKEYS:
        r['degraded'] = {}

H = {}
for r in recs:
    k = knee(r['healthy'])
    if k is not None:
        H[(r['scale']['nPod'], round(r['beta'], 3), r['seed'])] = k

# ---------- 1. 标定集：8 台 ----------
uL_vals, uC_vals, f = [], [], {}
for r in recs:
    s = r['scale']
    if s['nPod'] != 2 or abs(s.get('degrade', 0.8) - 0.8) > 1e-9:
        continue
    h = knee(r['healthy']) or H.get((2, round(r['beta'], 3), r['seed']))
    if h is None:
        continue
    if abs(r['beta'] - 0.5) < 1e-9 or abs(r['beta'] - 0.55) < 1e-9:
        uL_vals.append(h * (1 - r['beta']) / r['beta'])
    if abs(r['beta'] - 0.6) < 1e-9:
        uC_vals.append(h)
        for pol in ('oblivious', 'adaptive'):
            a = knee((r.get('degraded') or {}).get(pol))
            if a is not None:
                f.setdefault(pol, []).append(a / h)

u_L = ms(uL_vals)[0]
u_C8 = ms(uC_vals)[0]
f_obl = ms(f['oblivious'])[0]
f_ada = ms(f['adaptive'])[0]
d0 = 0.8
delta = {'oblivious': f_obl - d0, 'adaptive': f_ada - (P - K + K * d0) / P}

print('=' * 80)
print('标定集（8 台, d=0.8）：u_L = %.4f (n=%d)  u_C = %.4f (n=%d)  f_obl = %.4f  f_ada = %.4f'
      % (u_L, len(uL_vals), u_C8, len(uC_vals), f_obl, f_ada))
print('  相对名义值的偏移：obl %+.3f，ada %+.3f' % (delta['oblivious'], delta['adaptive']))

# ---------- 2. 盲测 16/32 台 ----------
rows = []
for r in recs:
    s = r['scale']
    npod, deg = s['nPod'], round(s.get('degrade', 0.8), 3)
    if npod not in (4, 8):
        continue
    h = knee(r['healthy']) or H.get((npod, round(r['beta'], 3), r['seed']))
    o = knee((r.get('degraded') or {}).get('oblivious'))
    a = knee((r.get('degraded') or {}).get('adaptive'))
    if None in (h, o, a):
        continue   # 三态齐全才配对（与 report_numbers_n6.py 一致）
    for pol, val in (('oblivious', o), ('adaptive', a)):
        rows.append(dict(npod=npod, beta=round(r['beta'], 3), deg=deg, pol=pol,
                         meas=val / h, uC_scale=h))

# 每个 (nPod, beta, deg) 的规模级 u_C：用健康扫描在 β=0.60 的均值
uC_scale = {}
for npod in (4, 8):
    vals = [v for (p, b, sd), v in H.items() if p == npod and abs(b - 0.6) < 1e-9]
    if vals:
        uC_scale[npod] = ms(vals)[0]
print('  各规模 u_C（健康扫描 β=0.60）：%s'
      % {('%d 台' % (p * 4)): round(v, 4) for p, v in sorted(uC_scale.items())})


def predict(beta, deg, pol, u_C):
    fn = deg if pol == 'oblivious' else (P - K + K * deg) / P
    fv = fn + delta[pol]
    beff = u_C / (u_C + u_L)
    onset = fv * u_C / (fv * u_C + u_L)
    if beta < onset:
        return 1.0
    if beta >= beff:
        return fv
    return fv * (u_C / u_L) * (1 - beta) / beta


agg = {}
for row in rows:
    key = (row['npod'], row['deg'], row['pol'])
    e_arg = [
        abs(row['meas'] - predict(row['beta'], row['deg'], row['pol'], u_C8)),
        abs(row['meas'] - predict(row['beta'], row['deg'], row['pol'], uC_scale[row['npod']])),
    ]
    agg.setdefault(key, {'A': [], 'B': [], 'base': row['beta']})
    agg[key]['A'].append(e_arg[0])
    agg[key]['B'].append(e_arg[1])

print()
print('=' * 80)
print('盲测误差（百分点；A = u_C 沿用 8 台值，B = 每个规模重测一次 u_C）')
print('=' * 80)
print('%-8s %-5s %-10s %4s   %-16s %-16s' % ('台数', 'd', '策略', 'n', 'A: 均值/最大', 'B: 均值/最大'))
allA, allB = [], []
for key in sorted(agg):
    a, b = agg[key]['A'], agg[key]['B']
    allA += a
    allB += b
    print('%-8s %-5.2f %-10s %4d   %6.2f / %6.2f    %6.2f / %6.2f'
          % ('%d' % (key[0] * 4), key[1], key[2], len(a),
             sum(a) / len(a) * 100, max(a) * 100,
             sum(b) / len(b) * 100, max(b) * 100))
print('-' * 80)
print('全部留出点：A 平均 %.2f / 最大 %.2f 点；B 平均 %.2f / 最大 %.2f 点'
      % (sum(allA) / len(allA) * 100, max(allA) * 100,
         sum(allB) / len(allB) * 100, max(allB) * 100))

# 只统计平台（β 高于该规模 β_eff 的点）
print()
print('只看平台点（β ≥ β_eff）的误差：')
for tag, ucf in (('A', lambda p: u_C8), ('B', lambda p: uC_scale[p])):
    errs = []
    for row in rows:
        u = ucf(row['npod'])
        if row['beta'] >= u / (u + u_L):
            errs.append(abs(row['meas'] - predict(row['beta'], row['deg'], row['pol'], u)))
    print('  %s: 平均 %.2f 点、最大 %.2f 点（n=%d）'
          % (tag, sum(errs) / len(errs) * 100, max(errs) * 100, len(errs)))

# ---- 逐格明细：β=0.60 平台格 + 16 台过渡带 ----
print()
print('逐格残差（B 口径；正 = 预测偏高）：')
cells = {}
for row in rows:
    u = uC_scale[row['npod']]
    e = (predict(row['beta'], row['deg'], row['pol'], u) - row['meas']) * 100
    cells.setdefault((row['npod'], row['deg'], row['beta']), []).append(e)
for key in sorted(cells):
    npod, deg, beta = key
    v = cells[key]
    tag = 'platform' if abs(beta - 0.6) < 1e-9 else 'transition'
    print('  %-2d 台  d=%.2f  β=%.2f  %-10s  n=%2d  均值 %+5.2f  最大|残差| %5.2f'
          % (npod * 4, deg, beta, tag, len(v), sum(v) / len(v), max(abs(x) for x in v)))
plat = [abs(x) for k, v in cells.items() if abs(k[2] - 0.6) < 1e-9 for x in v]
print('  β=0.60 平台格总体：平均 %.2f 点、最大 %.2f 点（n=%d）'
      % (sum(plat) / len(plat), max(plat), len(plat)))

# ---- 平台格：按 (台数, d, 策略) 的格均值误差 ----
print()
print('平台格（β=0.60）按 (台数, d, 策略) 的格均值（正 = 预测偏高）：')
cms = {}
for row in rows:
    if abs(row['beta'] - 0.6) > 1e-9:
        continue
    u = uC_scale[row['npod']]
    p = predict(row['beta'], row['deg'], row['pol'], u)
    cms.setdefault((row['npod'], row['deg'], row['pol']), []).append(row['meas'] - p)
cm_abs = []
for k in sorted(cms):
    v = cms[k]
    m = sum(v) / len(v) * 100
    cm_abs.append(abs(m))
    print('  %-2d 台  d=%.2f  %-9s  n=%2d  残差 %+6.2f 点' % (k[0] * 4, k[1], k[2], len(v), m))
print('  格均值误差：最大 %.2f 点，平均 %.2f 点（n=%d 格）'
      % (max(cm_abs), sum(cm_abs) / len(cm_abs), len(cm_abs)))