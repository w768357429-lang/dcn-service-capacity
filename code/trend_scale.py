"""规模趋势检验：把"规模无关"写成一条可证伪的斜率，而不是一对对 p 值。

做法
1) 取 β=0.60、degrade=0.8 的全部逐种子配对（8/16/32 台），算每个种子的
   gap_i = (ρ_ada − ρ_obl)/ρ_obl × 100，与 ρ_h。
2) OLS 拟合 y = a + b·log2(nPod)：b 的单位是"每翻一倍规模变化多少点"。
   给出 b 的 95% CI（df = n−2）。若 CI 含 0 且半宽很小，"无趋势"就变成一个
   有上下界的定量结论，比"两组差异不显著"强。
3) 同时给池化均值与 95% CI，以及 32 台相对 8 台的原始位移。
"""
import json, math, os

FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl',
         'stage3_trim_npod4_b052.jsonl', 'stage3_trim_npod4_b054.jsonl',
         'stage3_trim_npod4_b056.jsonl',
         'stage3_d06redo.jsonl', 'stage3_npod8_b06_extra.jsonl']
SUPERSEDED = {('stage3_degrade_npod4.jsonl', 0.6)}
ROOT = os.path.abspath(os.environ.get("REPRO_DATA", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))


def load():
    recs = []
    for f in FILES:
        p = os.path.join(ROOT, f)
        if not os.path.exists(p):
            print('[warn] missing', f); continue
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                r.setdefault('scale', {})
                r['scale'].setdefault('degrade', 0.8)
                if (f, round(r['scale']['degrade'], 3)) in SUPERSEDED:
                    continue
                recs.append(r)
    return recs


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def ms(x):
    m = sum(x) / len(x)
    return m, (math.sqrt(sum((v - m) ** 2 for v in x) / (len(x) - 1)) if len(x) > 1 else 0.0)


def tcrit(df):
    tab = {3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
           10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131,
           16: 2.120, 17: 2.110, 18: 2.101, 19: 2.093, 20: 2.086}
    if df in tab: return tab[df]
    lo = max(k for k in tab if k <= df)
    return tab[lo]


def ols(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxx = sum((a - mx) ** 2 for a in x)
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    b1 = sxy / sxx
    b0 = my - b1 * mx
    res = [yy - (b0 + b1 * xx) for xx, yy in zip(x, y)]
    dof = n - 2
    s2 = sum(r * r for r in res) / dof
    se = math.sqrt(s2 / sxx)
    tc = tcrit(dof)
    return b0, b1, se, (b1 - tc * se, b1 + tc * se), math.sqrt(s2)


recs = load()
H = {}
for r in recs:
    k = knee(r['healthy'])
    if k is not None:
        H[(r['scale']['nPod'], round(r['beta'], 3), r['seed'])] = k

rows = []      # (nPod, seed, gap, rho_h or None)
for r in recs:
    if abs(r['beta'] - 0.6) > 1e-9: continue
    if abs(r['scale']['degrade'] - 0.8) > 1e-9: continue
    h = knee(r['healthy']) or H.get((r['scale']['nPod'], 0.6, r['seed']))
    o = knee(r['degraded'].get('oblivious'))
    a = knee(r['degraded'].get('adaptive'))
    # gap = (a - o) / o needs only the two degraded knees; keep healthy-knee
    # metrics on the subset where rho_h is defined.
    if None in (o, a): continue
    rows.append((r['scale']['nPod'], r['seed'], (a - o) / o * 100, h))

print('逐种子样本（β=0.60, d=0.8）')
for n in (2, 4, 8):
    g = sorted([x for x in rows if x[0] == n], key=lambda z: z[1])
    gg = [v[2] for v in g]
    m, sd = ms(gg)
    gh = [v[3] for v in g if v[3] is not None]
    mh, sh = ms(gh) if gh else (float('nan'), float('nan'))
    print(f'  nPod={n} ({4*n} 台) n_gap={len(g)} gap={m:6.2f}±{sd:5.2f}  '
          f'n_h={len(gh)} rho_h={mh:.4f}±{sh:.4f}  seeds_gap={[v[1] for v in g]}  '
          f'seeds_h={[v[1] for v in g if v[3] is not None]}')

print('\nA. gap 对 log2(nPod) 的斜率')
x = [math.log2(v[0]) for v in rows]
y = [v[2] for v in rows]
b0, b1, se, ci, rsd = ols(x, y)
mm, ss = ms(y)
print(f'  n={len(y)}  pooled mean={mm:.2f} ± {ss:.2f} (sd)  SE={ss/math.sqrt(len(y)):.2f}')
print(f'  slope = {b1:+.2f} 点/翻倍  SE={se:.2f}  95%CI [{ci[0]:+.2f}, {ci[1]:+.2f}]  残差 sd={rsd:.2f}')
print(f'  → 四倍规模（2 次翻倍；8→32 台）总位移的 CI 上界 = {2*max(abs(ci[0]), abs(ci[1])):.1f} 点')

print('\nB. u_C = rho_h 对 log2(nPod) 的斜率')
rows_h = [v for v in rows if v[3] is not None]
xh = [math.log2(v[0]) for v in rows_h]
y2 = [v[3] for v in rows_h]
b0b, b1b, seb, cib, rsdb = ols(xh, y2)
print(f'  n_h={len(rows_h)}  slope = {b1b*100:+.2f} 点/翻倍  95%CI [{cib[0]*100:+.2f}, {cib[1]*100:+.2f}] 残差 sd={rsdb*100:.2f}')
print(f'  8 台 → 32 台：{ms([v[3] for v in rows_h if v[0]==2])[0]*100:.2f} → '
      f'{ms([v[3] for v in rows_h if v[0]==8])[0]*100:.2f} 点，位移 '
      f'{(ms([v[3] for v in rows_h if v[0]==2])[0]-ms([v[3] for v in rows_h if v[0]==8])[0])*100:+.2f} 点')

print('\nC. 相对量级（供正文措辞用）')
print(f'  gap 池化 {mm:.1f}；±5 点 = {5/mm*100:.0f}% 的效果量；±6 点 = {6/mm*100:.0f}%')
print(f'  32 台相对 8 台位移 {ms([v[2] for v in rows if v[0]==8])[0]-ms([v[2] for v in rows if v[0]==2])[0]:+.2f} 点'
      f'（占 {abs(ms([v[2] for v in rows if v[0]==8])[0]-ms([v[2] for v in rows if v[0]==2])[0])/mm*100:.0f}%）')