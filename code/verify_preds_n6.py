# -*- coding: utf-8 -*-
"""核对 Table 4 / Table 5 的 pred 列与正文残差：模型预测一律用 holdout_calib.py 的公式。

常数：u_L = 8 台 β=0.50/0.55 逐种子 ρ_h(1−β)/β 池化；
      u_C = 各规模健康 β=0.60 均值；f_obl/f_ada = 8 台 β=0.60 降级保留率均值。
只读。
"""
import json, math, os

D = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl',
         'stage3_trim_npod4_b052.jsonl', 'stage3_trim_npod4_b054.jsonl',
         'stage3_trim_npod4_b056.jsonl',
         'stage3_d06redo.jsonl', 'stage3_npod8_b06_extra.jsonl',
         'stage3_npod8_beta050_extra.jsonl', 'stage3_npod8_beta055_extra.jsonl',
         'stage3_npod8_beta052_extra.jsonl', 'stage3_npod8_beta052_fix.jsonl',
         'stage3_npod8_beta054_extra.jsonl', 'stage3_npod8_beta054_low.jsonl',
         'stage3_npod8_beta056_extra.jsonl', 'stage3_npod8_beta056_low.jsonl']
SUPERSEDED = {('stage3_degrade_npod4.jsonl', 0.6)}


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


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

cache = {}
for r in recs:
    s = r['scale']
    npod, beta, deg = s['nPod'], round(r['beta'], 3), round(s.get('degrade', 0.8), 3)
    h = knee(r['healthy']) or H.get((npod, beta, r['seed']))
    o = knee((r.get('degraded') or {}).get('oblivious'))
    a = knee((r.get('degraded') or {}).get('adaptive'))
    if None in (h, o, a):
        continue   # 与 report_numbers_n6.py 相同：三态齐全才配对
    cache.setdefault((npod, beta, deg, 'oblivious'), []).append(o / h)
    cache.setdefault((npod, beta, deg, 'adaptive'), []).append(a / h)


def m(npod, beta, deg, pol):
    v = cache.get((npod, beta, deg, pol), [])
    return (sum(v) / len(v), len(v)) if v else (None, 0)


uL_vals = [h * (1 - b) / b for (p, b, s), h in H.items()
           if p == 2 and (abs(b - 0.5) < 1e-9 or abs(b - 0.55) < 1e-9)]
uL = sum(uL_vals) / len(uL_vals)
uC = {}
for npod in (2, 4, 8):
    v = [h for (p, b, s), h in H.items() if p == npod and abs(b - 0.6) < 1e-9]
    uC[npod] = sum(v) / len(v)
fobl, _ = m(2, 0.60, 0.8, 'oblivious')
fada, _ = m(2, 0.60, 0.8, 'adaptive')
print('constants: uL=%.5f  uC=%s  f_obl=%.5f  f_ada=%.5f' %
      (uL, {k: round(v, 5) for k, v in uC.items()}, fobl, fada))


def pred(beta, pol, npod):
    fv = fobl if pol == 'oblivious' else fada
    u = uC[npod]
    beff = u / (u + uL)
    onset = fv * u / (fv * u + uL)
    if beta < onset:
        return 1.0
    if beta >= beff:
        return fv
    return fv * (u / uL) * (1 - beta) / beta


def inv_uC(r, beta, pol):
    fv = fobl if pol == 'oblivious' else fada
    return r * uL * beta / (fv * (1 - beta))


print()
print('%-4s %-5s %-6s | %-8s %-8s %-8s | %-8s %-8s %-8s' %
      ('srv', 'beta', 'pol', 'pred', 'meas', 'pred-meas', 'n', 'inv_uC', ''))
for npod in (2, 4, 8):
    for beta in (0.50, 0.52, 0.54, 0.55, 0.56, 0.60):
        for pol in ('oblivious', 'adaptive'):
            v, n = m(npod, beta, 0.8, pol)
            if v is None:
                continue
            p = pred(beta, pol, npod)
            print('%-4d %-5.2f %-6s | %.4f  %.4f  %+7.2f   | %-8d %-8.3f' %
                  (npod * 4, beta, pol[:3], p, v, (p - v) * 100, n, inv_uC(v, beta, pol)))
    print()
print('beta_eff/onsets:')
for npod in (2, 4, 8):
    beff = uC[npod] / (uC[npod] + uL)
    o1 = fobl * uC[npod] / (fobl * uC[npod] + uL)
    o2 = fada * uC[npod] / (fada * uC[npod] + uL)
    print('  %2d srv: beta_eff=%.4f  onset_obl=%.4f  onset_ada=%.4f' % (npod * 4, beff, o1, o2))