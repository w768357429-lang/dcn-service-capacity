"""写稿数字（第三版）：统一按 §4.3 的"出网格即剔除"规则，并允许跨批次取健康拐点。

规则：
1) 拐点 = deadline 0.5 且 tag=='ok'；below-grid / above-grid 一律剔除。
2) 健康拐点按 (nPod, beta, seed) 查；本记录自带且 ok 就用，否则从同键别的记录借
   （降级批次用 STAGE3_SKIP_HEALTHY 跳过健康态时必需，健康态本身与 degrade 无关）。
3) 保留率与策略差按种子配对；配对要求三态齐全。
4) v3 增补：scale3_trim_* （β=0.52/0.54/0.56 对称三点）与 stage3_d06redo（d=0.6 整行重跑）。
   stage3_degrade_npod4.jsonl 里同键的旧 d=0.6 记录被 redo 取代，显式剔除以免重复计数。
"""
import json, math, os

FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl',
         'stage3_trim_npod4_b052.jsonl', 'stage3_trim_npod4_b054.jsonl',
         'stage3_trim_npod4_b056.jsonl',
         'stage3_d06redo.jsonl', 'stage3_npod8_b06_extra.jsonl',
         # 32 台补 β 点（2026-12-14 21:49 起跑，2026-12-18 17:20 修复批收尾）
         'stage3_npod8_beta050_extra.jsonl', 'stage3_npod8_beta055_extra.jsonl',
         'stage3_npod8_beta052_extra.jsonl', 'stage3_npod8_beta052_fix.jsonl',
         'stage3_npod8_beta054_extra.jsonl', 'stage3_npod8_beta054_low.jsonl',
         'stage3_npod8_beta056_extra.jsonl', 'stage3_npod8_beta056_low.jsonl']

SUPERSEDED = {('stage3_degrade_npod4.jsonl', 0.6)}


def load():
    recs = []
    D = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))
    for f in FILES:
        p = os.path.join(D, f)
        if not os.path.exists(p):
            print('[warn] missing', f); continue
        for line in open(p):
            if lineup := line.strip():
                r = json.loads(lineup)
                r.setdefault('scale', {})
                r['scale'].setdefault('degrade', 0.8)
                if (f, round(r['scale']['degrade'], 3)) in SUPERSEDED:
                    continue
                r['_file'] = f
                recs.append(r)
    return recs


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def ms(x):
    m = sum(x) / len(x)
    sd = math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.0
    return m, sd


def med(x):
    x = sorted(x); n = len(x)
    return x[n // 2] if n % 2 else 0.5 * (x[n // 2 - 1] + x[n // 2])


def betainc(a, b, x):
    if x <= 0: return 0.0
    if x >= 1: return 1.0
    lb = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    front = math.exp(math.log(x) * a + math.log(1 - x) * b - lb) / a
    f, c, d = 1.0, 1.0, 0.0
    for i in range(200):
        m = i // 2
        if i == 0: num = 1.0
        elif i % 2 == 0: num = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m))
        else: num = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))
        d = 1.0 + num * d; d = 1e-30 if abs(d) < 1e-30 else d; d = 1.0 / d
        c = 1.0 + num / c; c = 1e-30 if abs(c) < 1e-30 else c
        f *= c * d
        if abs(c * d - 1.0) < 1e-12: break
    tail = front * (f - 1.0)
    return tail if x < (a + 1) / (a + b + 2) else 1 - betainc(b, a, 1 - x)


def p_paired(x, y):
    d = [a - b for a, b in zip(x, y)]
    n = len(d); m = sum(d) / n
    if n < 2: return float('nan')
    sd = math.sqrt(sum((v - m) ** 2 for v in d) / (n - 1))
    if sd == 0: return 0.0
    t = m / (sd / math.sqrt(n))
    return betainc(0.5 * (n - 1), 0.5, (n - 1) / (n - 1 + t * t))


recs = load()

# 去重：β=0.54/0.56 的 *_low 修复批与 *_extra 主批同种子重叠。修复批在其更低的窗口里
# 同时跑 obl 与 ada，配对自洽；主批的 s3 虽是 ok，但与修复批同种子重复计数。
# 保留主批的健康拐点（降级批 SKIP_HEALTHY 需要借），只清掉被修复批取代的降级面。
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

print('=' * 84)
print('A. 配对：保留率 / 策略差（健康拐点允许跨批次借）')
print('=' * 84)
print(f"{'nPod':>4} {'beta':>5} {'degr':>5} {'n_r/g':>7} {'r_obl':>15} {'r_ada':>15} {'gap%':>13} {'p':>8}")
GROUP = {}
for r in recs:
    GROUP.setdefault((r['scale']['nPod'], round(r['beta'], 3), round(r['scale']['degrade'], 3)), []).append(r)

SUMMARY = {}
for key in sorted(GROUP):
    g = GROUP[key]
    ro, ra, gp, oo, aa = [], [], [], [], []
    for r in g:
        h = knee(r['healthy']) or H.get((r['scale']['nPod'], round(r['beta'], 3), r['seed']))
        o = knee(r['degraded'].get('oblivious'))
        a = knee(r['degraded'].get('adaptive'))
        # gap/pairing needs only the degraded knees; retention needs rho_h too.
        if None not in (o, a):
            gp.append((a - o) / o * 100); oo.append(o); aa.append(a)
        if None in (h, o, a): continue
        ro.append(o / h); ra.append(a / h)
    if not gp:
        print(f"{key[0]:>4} {key[1]:>5} {key[2]:>5} {0:>3}/0   无有效配对")
        continue
    SUMMARY[key] = dict(n=len(ro), ng=len(gp), ro=ms(ro), ra=ms(ra), gap=ms(gp), p=p_paired(aa, oo))
    s = SUMMARY[key]
    print(f"{key[0]:>4} {key[1]:>5} {key[2]:>5} {s['n']:>3}/{s['ng']:<3} "
          f"{s['ro'][0]:.4f}±{s['ro'][1]:.4f} {s['ra'][0]:.4f}±{s['ra'][1]:.4f} "
          f"{s['gap'][0]:>6.1f}±{s['gap'][1]:.1f} {s['p']:>8.4f}")

print()
print('=' * 84)
print('B. u_L 池化（β<0.588 的每种子 u_L = ρ_h(1−β)/β）与 u_C')
print('=' * 84)
uL_all = []
SEEDKEYS = {(r['scale']['nPod'], round(r['beta'], 3), r['seed']) for r in recs
            if abs(r['scale']['degrade'] - 0.8) < 1e-9}
for npod in (2, 4, 8):
    for beta in (0.5, 0.55, 0.6):
        vals = []
        for (p, b, s) in sorted(SEEDKEYS):
            if p != npod or abs(b - beta) > 1e-9: continue
            h = H.get((npod, round(beta, 3), s))
            if h is None: continue
            if beta < 0.588:
                vals.append(h * (1 - beta) / beta)
            else:
                vals.append(h)
        if not vals: continue
        m, sd = ms(vals)
        tag = 'u_L' if beta < 0.588 else 'u_C'
        print(f'nPod={npod} beta={beta}: {tag} = {m:.4f} ± {sd:.4f} (n={len(vals)})')
        if beta < 0.588: uL_all += vals
print(f'>>> u_L 池化（8+16 台全部种子）: {ms(uL_all)[0]:.4f} ± {ms(uL_all)[1]:.4f} (n={len(uL_all)})')

print()
print('=' * 84)
print('C. 尾延迟：各规模健康态在 ρ=0.80 / 0.84 处的线性插值（按 ρ 排序后插值）')
print('=' * 84)
for npod in (2, 4, 8):
    rows = []
    for r in recs:
        if r['scale']['nPod'] != npod or abs(r['beta'] - 0.6) > 1e-9: continue
        if abs(r['scale']['degrade'] - 0.8) > 1e-9: continue
        rows += r['healthy'].get('rows', [])
    if not rows: continue
    for target in (0.80, 0.84):
        vals = []
        for seed in sorted({x['seed'] for x in rows}):
            pts = sorted([x for x in rows if x['seed'] == seed], key=lambda z: z['rho'])
            lo = None
            for i in range(len(pts) - 1):
                if pts[i]['rho'] <= target <= pts[i + 1]['rho']:
                    lo = (pts[i], pts[i + 1]); break
            if lo is None: continue
            a, b = lo
            w = (target - a['rho']) / (b['rho'] - a['rho'])
            vals.append([a['rctMean'] + w * (b['rctMean'] - a['rctMean']),
                         a['rctP95'] + w * (b['rctP95'] - a['rctP95']),
                         a['rctP99'] + w * (b['rctP99'] - a['rctP99'])])
        if not vals: continue
        meanm = ms([v[0] for v in vals]); meanp = ms([v[1] for v in vals])
        print(f'nPod={npod} rho={target}: mean={meanm[0]*1000:.0f}ms  p95={meanp[0]*1000:.0f}ms '
              f'(n={len(vals)})  p99={ms([v[2] for v in vals])[0]*1000:.0f}ms')

print()
print('=' * 84)
print('D. 单点 wall time（中位数；含全部批次）')
print('=' * 84)
for npod in (2, 4, 8):
    for tag in ('healthy', 'oblivious', 'adaptive'):
        vals = []
        for r in recs:
            if r['scale']['nPod'] != npod: continue
            d = r['healthy'] if tag == 'healthy' else r['degraded'].get(tag)
            vals += [row['wallSec'] for row in (d or {}).get('rows', []) if row.get('wallSec')]
        if vals:
            print(f'nPod={npod:>2} {tag:<10} rows={len(vals):>4} median={med(vals):.1f}s  '
                  f'mean={ms(vals)[0]:.1f}s  p10={sorted(vals)[len(vals)//10]:.1f}  p90={sorted(vals)[9*len(vals)//10]:.1f}')

print()
print('=' * 84)
print('E. 理论容量常数（确认 §5 的 λ_h）')
print('=' * 84)
for npod in (2, 4, 8):
    NSRV = npod * 4
    B = min(npod * 8 * 300, NSRV * 8 * 100)
    L = NSRV * 600
    REQ = 16.777216
    print(f'nPod={npod}: B_agg={B} Mb/s, L_agg={L} Mb/s, '
          f'lam_h(0.5)={min(B/0.5, L/0.5)/REQ:.1f}, lam_h(0.55)={min(B/0.55, L/0.45)/REQ:.1f}, '
          f'lam_h(0.6)={min(B/0.6, L/0.4)/REQ:.1f}')

