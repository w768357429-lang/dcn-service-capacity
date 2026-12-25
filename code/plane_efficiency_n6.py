"""把「1.04·d 偏移」换算成各平面的链路利用率，看它是不是一个可解释的量。

思路（不需要任何新实验）：
  归一化负载 ρ 就是跨 pod 上联类的利用率（β=0.60 时上联是瓶颈类，§5.4 已证）。
  一个 pod 一个平面只有一条 300 Mbit/s 上联，所以
    健康态拐点 ρ_h            = 8 个平面【同时】接近饱和时的利用率
    oblivious 降级拐点 ρ_obl  = 7 个健康平面的利用率（= ρ_obl 本身）
                              降级平面利用率 = ρ_obl / d   （它只承载 1/8 需求、容量却是 d×300）
    adaptive 降级拐点 ρ_ada   = 8 个平面【同时】接近饱和（按残余容量加权后利用率相等）
                              利用率 = ρ_ada × P/(P−k+kd)
  若「1.04·d」是真实机制，则应当看到：单一饱和平面能撑到的利用率 > 八平面同时饱和时的利用率，
  且这个差值与降级深度 d 无关；adaptive 下没有这个差值。

口径与 report_numbers2.py / analyze_degrade.py 一致：deadline 0.5、tag=='ok'、
健康拐点按 (nPod,beta,seed) 借；d=0.6 整行用重跑记录 stage3_d06redo.jsonl，
stage3_degrade_npod4.jsonl 里的旧 d=0.6 行跳过，不使用填充值。
"""
import json
import math
import os

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(BASE, "..", "data")))
FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_d06redo.jsonl',
         'stage3_npod8_deg.jsonl', 'stage3_npod8_b06_extra.jsonl']
P = 8   # 平面数
K = 1   # 降级平面数


def load():
    recs = []
    for f in FILES:
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            p = os.path.join(os.getcwd(), f)
        if not os.path.exists(p):
            print('[warn] missing', f)
            continue
        for line in open(p, encoding='utf-8'):
            if line.strip():
                r = json.loads(line)
                r.setdefault('scale', {})
                r['scale'].setdefault('degrade', 0.8)
                # d=0.6 的旧行已被 stage3_d06redo.jsonl 取代，不再参与统计
                if (f == 'stage3_degrade_npod4.jsonl'
                        and abs(r.get('beta', 0.0) - 0.60) < 1e-9
                        and abs(r['scale']['degrade'] - 0.60) < 1e-9):
                    continue
                recs.append(r)
    return recs


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def ms(x):
    if not x:
        return float('nan'), float('nan'), 0
    m = sum(x) / len(x)
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.0
    return m, sd, len(x)


recs = load()

# 健康拐点按 (nPod, beta, seed) 索引
H = {}
for r in recs:
    k = knee(r['healthy'])
    if k is not None:
        H[(r['scale']['nPod'], round(r['beta'], 3), r['seed'])] = k

print('=' * 96)
print('A. 健康态：8 个平面同时饱和时的利用率 ρ_h（= u_C，β=0.60）')
print('=' * 96)
for npod in (2, 4, 8):
    vals = [v for (n, b, s), v in H.items() if n == npod and abs(b - 0.60) < 1e-9]
    m, sd, n = ms(vals)
    print(f'  nPod={npod} ({npod*4:>2} 台): ρ_h = {m:.4f} ± {sd:.4f} (n={n})')

print()
print('=' * 96)
print('B. 降级态：各平面在拐点处的链路利用率（β=0.60，三个规模）')
print('=' * 96)
print(f"{'台数':>4} {'d':>5} {'n':>3} {'r_obl':>16} {'r_obl/d':>8} | "
      f"{'降级平面':>16} {'健康平面':>16} | {'adaptive 八平面':>16} {'r_ada/f_ada':>12}")
print('-' * 96)

GROUP = {}
for r in recs:
    if abs(r['beta'] - 0.60) > 1e-9:
        continue
    GROUP.setdefault((r['scale']['nPod'], round(r['scale']['degrade'], 3)), []).append(r)

rows_out = []
for (npod, d) in sorted(GROUP, key=lambda k: (k[0], -k[1])):
    u_deg, u_hlth, u_ada, ro, ra = [], [], [], [], []
    for r in GROUP[(npod, d)]:
        h = knee(r['healthy']) or H.get((npod, 0.6, r['seed']))
        o = knee(r['degraded'].get('oblivious'))
        a = knee(r['degraded'].get('adaptive'))
        if None in (h, o, a):
            continue
        u_deg.append(o / d)      # 降级平面利用率
        u_hlth.append(o)         # 同一时刻 7 个健康平面的利用率
        u_ada.append(a * P / (P - K + K * d))   # adaptive 下八平面利用率相等
        ro.append(o / h)
        ra.append(a / h)
    if not ro:
        continue
    f_ada = (P - K + K * d) / P
    m1, s1, n = ms(u_deg)
    m2, s2, _ = ms(u_hlth)
    m3, s3, _ = ms(u_ada)
    mro, sro, _ = ms(ro)
    mra, sra, _ = ms(ra)
    print(f'{npod*4:>4} {d:>5.2f} {n:>3} {mro:>7.4f}±{sro:<7.4f} {mro/d:>8.4f} | '
          f'{m1:>7.4f}±{s1:<7.4f} {m2:>7.4f}±{s2:<7.4f} | '
          f'{m3:>7.4f}±{s3:<7.4f} {mra/f_ada:>12.4f}')
    rows_out.append((npod, d, n, mro / d, m1, m2, m3, mra / f_ada))

print()
print('=' * 96)
print('C. 判读')
print('=' * 96)
for npod in (2, 4, 8):
    sub = [r for r in rows_out if r[0] == npod]
    if not sub:
        continue
    print(f'  --- {npod*4} 台 ---')
    print('    单一饱和平面(降级平面,obl): ' + ', '.join(f'{r[4]:.3f}' for r in sub))
    print('    八平面同时饱和(adaptive):   ' + ', '.join(f'{r[6]:.3f}' for r in sub))
    print('    同一时刻七个健康平面:       ' + ', '.join(f'{r[5]:.3f}' for r in sub))
    print('    差值(单一−八平面):          ' + ', '.join(f'{r[4]-r[6]:+.3f}' for r in sub))
    print('    r_obl/d:                    ' + ', '.join(f'{r[3]:.4f}' for r in sub))

