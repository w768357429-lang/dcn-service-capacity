# -*- coding: utf-8 -*-
"""对照组：4 参数 logistic 拟合 8 台数据，原样搬到 16/32 台，与两效率闭式模型盲测对比。

问题：审稿人会问"为什么不直接拟合一条曲线"。
做法：同样只用 8 台、d=0.8 的六个 β 格（0.50/0.52/0.54/0.55/0.56/0.60），
每种策略各自拟合 r = L + (U-L)/(1+exp(k(β-x0)))（4 参数，两策略共 8 个），
然后把参数原样搬到 16/32 台预测；与两常数闭式模型（u_L 池化自 8 台、u_C 取
各规模健康拐点、f 取 8 台实测）的盲测误差对照。误差一律按格均值计。

另加一条匹配基线（knee-anchored logistic）：同一 logistic 家族，但给它与
闭式模型相同的目标规模健康膝信息——L=f_policy、U=1、x0=β_eff(target)=
u_C(target)/(u_C(target)+u_L)，每个策略只留一个斜率 k 在 8 台六格上拟合。
这样比较的是函数形状（分段平台+移动边界 对 对称 S 曲线），而不是信息量。

同时输出每个盲测格 n、格均值与 95% 置信半宽，标记 |误差| 是否超出该区间。
配对口径与 report_numbers_n6.py 相同：三态齐全（h、obl、ada）才计入。
只读，不写数据文件。
"""
import json, math, os
import numpy as np
from scipy.optimize import curve_fit
from scipy.stats import t as student_t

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
        print('[warn] missing', f); continue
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

# 逐种子配对保留率：三态齐全才计入（同 report_numbers_n6.py）
vals = {}   # (npod, beta, deg, pol) -> list of per-seed retention
for r in recs:
    s = r['scale']
    npod, beta, deg = s['nPod'], round(r['beta'], 3), round(s.get('degrade', 0.8), 3)
    h = knee(r['healthy']) or H.get((npod, beta, r['seed']))
    o = knee((r.get('degraded') or {}).get('oblivious'))
    a = knee((r.get('degraded') or {}).get('adaptive'))
    if None in (h, o, a):
        continue
    vals.setdefault((npod, beta, deg, 'oblivious'), []).append(o / h)
    vals.setdefault((npod, beta, deg, 'adaptive'), []).append(a / h)


def cell_mean(npod, beta, deg, pol):
    v = vals.get((npod, beta, deg, pol))
    return sum(v) / len(v) if v else None


# ---------------- 8 台标定 ----------------
BETAS8 = [0.50, 0.52, 0.54, 0.55, 0.56, 0.60]


def logistic(b, L, U, k, x0):
    return L + (U - L) / (1.0 + np.exp(k * (b - x0)))


fits = {}
fit_data = {}
for pol in ('oblivious', 'adaptive'):
    xs, ys = [], []
    for b in BETAS8:
        for v in vals.get((2, b, 0.8, pol), []):
            xs.append(b); ys.append(v)
    xs, ys = np.array(xs), np.array(ys)
    fit_data[pol] = (xs, ys)
    p0 = [0.80 if pol == 'oblivious' else 0.95, 1.0, 60.0, 0.56]
    bounds = ([0.5, 0.9, 1.0, 0.30], [1.0, 1.05, 400.0, 0.80])
    popt, _ = curve_fit(logistic, xs, ys, p0=p0, bounds=bounds, maxfev=20000)
    fits[pol] = popt
    resid = ys - logistic(xs, *popt)
    rmse = math.sqrt(float(np.mean(resid ** 2))) * 100
    print('logistic %-9s  L=%.4f U=%.4f k=%.1f x0=%.4f  in-sample RMSE=%.2f 点 (n=%d)'
          % (pol, *popt, rmse, len(xs)))

# ---------------- 两效率闭式模型（与 holdout_calib.py 同口径） ----------------
uL_vals = []
for (npod, beta, seed), h in H.items():
    if npod == 2 and (abs(beta - 0.5) < 1e-9 or abs(beta - 0.55) < 1e-9):
        uL_vals.append(h * (1 - beta) / beta)
u_L = sum(uL_vals) / len(uL_vals)
uC_vals = [h for (npod, beta, seed), h in H.items() if npod == 2 and abs(beta - 0.6) < 1e-9]
u_C8 = sum(uC_vals) / len(uC_vals)
f_obl = cell_mean(2, 0.60, 0.8, 'oblivious')
f_ada = cell_mean(2, 0.60, 0.8, 'adaptive')
uC_scale = {2: u_C8}
for npod in (4, 8):
    v = [h for (p, b, s), h in H.items() if p == npod and abs(b - 0.6) < 1e-9]
    uC_scale[npod] = sum(v) / len(v)
print('\n两效率模型标定（8 台）：u_L=%.4f  u_C=%.4f  f_obl=%.4f  f_ada=%.4f' % (u_L, u_C8, f_obl, f_ada))
print('各规模 u_C（健康 β=0.60）：16 台 %.4f，32 台 %.4f' % (uC_scale[4], uC_scale[8]))

# ---------------- 匹配基线：knee-anchored logistic ----------------
# 与闭式模型拿相同的目标规模健康膝：x0 = beta_eff(target)，L = f_policy，U = 1；
# 每策略仅拟合一个斜率 k。8 台 x0 用 u_C8 计算。
beta_eff = {p: uC_scale[p] / (uC_scale[p] + u_L) for p in uC_scale}
matched = {}
for pol in ('oblivious', 'adaptive'):
    f_pol = f_obl if pol == 'oblivious' else f_ada
    xs, ys = fit_data[pol]
    kfit, _ = curve_fit(lambda b, k: logistic(b, f_pol, 1.0, k, beta_eff[2]),
                        xs, ys, p0=[60.0], bounds=([1.0], [400.0]), maxfev=20000)
    matched[pol] = float(kfit[0])
    resid = ys - logistic(xs, f_pol, 1.0, matched[pol], beta_eff[2])
    rmse = math.sqrt(float(np.mean(resid ** 2))) * 100
    print('matched logistic %-9s L=%.4f U=1.0 k=%.2f x0_8=%.4f  in-sample RMSE=%.2f 点'
          % (pol, f_pol, matched[pol], beta_eff[2], rmse))
print('beta_eff(target): 8 台 %.4f，16 台 %.4f，32 台 %.4f'
      % (beta_eff[2], beta_eff[4], beta_eff[8]))


def matched_pred(beta, pay, npod):
    return float(logistic(beta, f_obl if pay == 'oblivious' else f_ada,
                          1.0, matched[pay], beta_eff[npod]))


def cell_ci95(npod, beta, pay):
    v = vals[(npod, beta, 0.8, pay)]
    n = len(v)
    if n < 2:
        return n, 0.0
    sd = float(np.std(v, ddof=1))
    return n, float(student_t.ppf(0.975, n - 1) * sd / math.sqrt(n))


def model_pred(beta, f, u_C):
    beff = u_C / (u_C + u_L)
    onset = f * u_C / (f * u_C + u_L)
    if beta < onset:
        return 1.0
    if beta >= beff:
        return f
    return f * (u_C / u_L) * (1 - beta) / beta


# ---------------- 盲测：16 / 32 台 d=0.8 ----------------
print('\n' + '=' * 118)
print('盲测误差（按格均值，百分点；正 = 预测偏高；* 表示 |误差| 超出该格均值 95% 置信半宽）')
print('=' * 118)
print('%-4s %-5s %-9s %-4s | %-26s | %-26s | %-26s'
      % ('台数', 'β', '策略', 'n±ci', 'logistic 4 参数', 'matched logistic', '两效率闭式（B 口径）'))
print('%-4s %-5s %-9s %-4s | %-11s %-14s | %-11s %-14s | %-11s %-14s'
      % ('', '', '', '', '预测', '误差', '预测', '误差', '预测', '误差'))

err = {}   # (npod, beta, pol) -> (log, matched, mod)
for npod in (4, 8):
    for beta in (0.50, 0.52, 0.54, 0.55, 0.56, 0.60):
        for pol in ('oblivious', 'adaptive'):
            m = cell_mean(npod, beta, 0.8, pol)
            if m is None:
                continue
            pl = float(logistic(beta, *fits[pol]))
            pq = matched_pred(beta, pol, npod)
            pm = model_pred(beta, f_obl if pol == 'oblivious' else f_ada, uC_scale[npod])
            n, hw = cell_ci95(npod, beta, pol)
            el, eq, em = (pl - m) * 100, (pq - m) * 100, (pm - m) * 100
            err[(npod, beta, pol)] = (el, eq, em)
            star = lambda e: '*' if abs(e) > hw * 100 else ' '
            print('%-4d %-5.2f %-9s %-4s | %.4f  %+6.2f%-1s     | %.4f  %+6.2f%-1s     | %.4f  %+6.2f%-1s'
                  % (npod * 4, beta, pol, '%d±%.1f' % (n, hw * 100),
                     pl, el, star(el), pq, eq, star(eq), pm, em, star(em)))

print('-' * 118)
for npod in (4, 8):
    n, hw = 0, 0
    for beta in (0.50, 0.52, 0.54, 0.55, 0.56, 0.60):
        for pol in ('oblivious', 'adaptive'):
            if (npod, beta, pol) in err:
                n += 1
    els = [abs(v[0]) for k, v in err.items() if k[0] == npod]
    eqs = [abs(v[1]) for k, v in err.items() if k[0] == npod]
    ems = [abs(v[2]) for k, v in err.items() if k[0] == npod]
    print('%2d 台（n=%2d 格）：logistic 平均 %.2f / 最大 %.2f 点；matched 平均 %.2f / 最大 %.2f 点；两效率 平均 %.2f / 最大 %.2f 点'
          % (npod * 4, n, sum(els) / n, max(els), sum(eqs) / n, max(eqs), sum(ems) / n, max(ems)))
els = [abs(v[0]) for v in err.values()]
eqs = [abs(v[1]) for v in err.values()]
ems = [abs(v[2]) for v in err.values()]
print('全部盲测格（n=%d）：logistic 平均|e| %.2f / 最大 %.2f 点；matched 平均|e| %.2f / 最大 %.2f 点；两效率 平均|e| %.2f / 最大 %.2f 点'
      % (len(els), sum(els) / len(els), max(els), sum(eqs) / len(eqs), max(eqs), sum(ems) / len(ems), max(ems)))

# ---------------- 样本内（8 台）对比 ----------------
print('\n样本内（8 台 d=0.8 六格）误差：')
ins_log, ins_match, ins_mod = [], [], []
for beta in BETAS8:
    for pol in ('oblivious', 'adaptive'):
        m = cell_mean(2, beta, 0.8, pol)
        if m is None:
            continue
        pl = float(logistic(beta, *fits[pol]))
        pq = matched_pred(beta, pol, 2)
        pm = model_pred(beta, f_obl if pol == 'oblivious' else f_ada, uC_scale[2])
        ins_log.append(abs(pl - m) * 100); ins_match.append(abs(pq - m) * 100); ins_mod.append(abs(pm - m) * 100)
print('  logistic 平均 %.2f / 最大 %.2f 点；matched 平均 %.2f / 最大 %.2f 点；两效率 平均 %.2f / 最大 %.2f 点（n=%d 格）'
      % (sum(ins_log) / len(ins_log), max(ins_log), sum(ins_match) / len(ins_match), max(ins_match),
         sum(ins_mod) / len(ins_mod), max(ins_mod), len(ins_log)))

print('\n32 台过渡带 oblivious 误差：logistic', [round(err[(8, b, 'oblivious')][0], 2) for b in (0.52, 0.54, 0.55, 0.56)],
      '; matched', [round(err[(8, b, 'oblivious')][1], 2) for b in (0.52, 0.54, 0.55, 0.56)])