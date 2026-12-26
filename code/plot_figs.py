"""生成论文的四张数据图（矢量 PDF + 200dpi PNG 供检查）。

数据来源：本机 stage3_*.jsonl，口径与 report_numbers_n6.py 一致
（deadline 0.5、tag=='ok' 才取；出网格剔除；降级批次健康态按 (nPod,beta,seed) 借；
d=0.6 整行用重跑记录 stage3_d06redo.jsonl，旧行跳过）。
模型曲线：Eq. (capacity-eff) 的 min 比值，参数取 §3.4 的校准值。
图中文字与公式由 LaTeX PGF 后端（pdflatex + text.usetex）直接排印，
使用模板正文同源的 Computer Modern 字体。
"""
import json, math, os
import numpy as np
import matplotlib
matplotlib.use('pgf')
import matplotlib.pyplot as plt

plt.rcParams.update({
    'pgf.texsystem': 'pdflatex',
    'text.usetex': True,
    'font.family': 'serif',
    'font.size': 8,
    'axes.labelsize': 8,
    'axes.titlesize': 8,
    'legend.fontsize': 7,
    'xtick.labelsize': 7.5,
    'ytick.labelsize': 7.5,
    'lines.linewidth': 1.2,
    'lines.markersize': 4,
    'axes.linewidth': 0.7,
    'xtick.major.width': 0.7,
    'ytick.major.width': 0.7,
    'savefig.bbox': 'tight',
    'savefig.pad_inches': 0.02,
})

FILES = ['stage3_npod2.jsonl', 'stage3_npod4.jsonl', 'stage3_npod8.jsonl',
         'stage3_degrade_npod4.jsonl', 'stage3_npod8_deg.jsonl',
         'stage3_npod8_b5055.jsonl',
         'stage3_trim_npod2_b052.jsonl', 'stage3_trim_npod2_b054.jsonl',
         'stage3_trim_npod2_b056.jsonl',
         'stage3_trim_npod4_b052.jsonl', 'stage3_trim_npod4_b054.jsonl',
         'stage3_trim_npod4_b056.jsonl', 'stage3_d06redo.jsonl', 'stage3_npod8_b06_extra.jsonl',
         'stage3_npod8_beta050_extra.jsonl', 'stage3_npod8_beta055_extra.jsonl',
         'stage3_npod8_beta052_extra.jsonl', 'stage3_npod8_beta052_fix.jsonl',
         'stage3_npod8_beta054_extra.jsonl', 'stage3_npod8_beta054_low.jsonl',
         'stage3_npod8_beta056_extra.jsonl', 'stage3_npod8_beta056_low.jsonl']
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
DATA = os.path.abspath(os.environ.get('REPRO_DATA', os.path.join(ROOT, 'data')))
OUT = os.path.join(ROOT, 'figs')
os.makedirs(OUT, exist_ok=True)

C_OBL = '#b03a2e'
C_ADA = '#1f4e79'
C_32 = '#4d4d4d'

# ---- 校准常数（与 §3.4 一致）
U_L = 0.6715
U_C = {2: 0.95678, 4: 0.87273, 8: 0.8655}
F_OBL, F_ADA = 0.83722, 0.9687

# 由 two-branch min 比值给出保留率（B=L=1 归一）
def retention_model(beta, f, uC, uL=U_L):
    num = min(f * uC / beta, uL / (1 - beta))
    den = min(uC / beta, uL / (1 - beta))
    return num / den

def onset(f, uC, uL=U_L):
    return f * uC / (f * uC + uL)


def knee(d):
    k = (d or {}).get('knee', {}).get('0.5', {})
    return k['rho'] if k.get('tag') == 'ok' else None


def load():
    recs = []
    for f in FILES:
        p = os.path.join(DATA, f)
        if not os.path.exists(p):
            continue
        for line in open(p):
            if line.strip():
                r = json.loads(line)
                r.setdefault('scale', {})
                r['scale'].setdefault('degrade', 0.8)
                # d=0.6 的旧行已被 stage3_d06redo.jsonl 取代，不再参与绘图
                if (f == 'stage3_degrade_npod4.jsonl'
                        and abs(r.get('beta', 0.0) - 0.60) < 1e-9
                        and abs(r['scale']['degrade'] - 0.60) < 1e-9):
                    continue
                r['_f'] = f
                recs.append(r)
    return recs


def ms(x):
    m = float(np.mean(x))
    sd = float(np.std(x, ddof=1)) if len(x) > 1 else 0.0
    return m, sd


recs = load()

# β=0.54/0.56 的 *_low 修复批与 *_extra 主批同种子重叠：保留主批健康拐点，清掉被取代的降级面。
LOWKEYS = {(r['scale']['nPod'], round(r['beta'], 3), r['seed'])
           for r in recs if '_low' in r['_f']}
for r in recs:
    if '_extra' in r['_f'] and (r['scale']['nPod'], round(r['beta'], 3), r['seed']) in LOWKEYS:
        r['degraded'] = {}
H = {}
for r in recs:
    k = knee(r['healthy'])
    if k is not None:
        H[(r['scale']['nPod'], round(r['beta'], 3), r['seed'])] = k

GROUP = {}
for r in recs:
    GROUP.setdefault((r['scale']['nPod'], round(r['beta'], 3),
                      round(r['scale']['degrade'], 3)), []).append(r)


def cell(npod, beta, degrade=0.8):
    """返回 (n, r_obl(mean,sd), r_ada(mean,sd), gap(mean,sd), rho_h(mean,sd))"""
    ro, ra, gp, hh = [], [], [], []
    seen_h = {}
    for r in GROUP.get((npod, round(beta, 3), round(degrade, 3)), []):
        h = knee(r['healthy']) or H.get((npod, round(beta, 3), r['seed']))
        o = knee(r['degraded'].get('oblivious'))
        a = knee(r['degraded'].get('adaptive'))
        if h and r['seed'] not in seen_h:
            seen_h[r['seed']] = h
        # gap needs only the two degraded knees; retention ratios need rho_h.
        if None not in (o, a):
            gp.append((a - o) / o * 100)
        if None in (h, o, a):
            continue
        ro.append(o / h); ra.append(a / h)
    hh = [seen_h[k] for k in sorted(seen_h)]
    return len(ro), ms(ro), ms(ra), ms(gp), ms(hh)


# =====================================================================
# 图 1：保留率随 β，8 台与 16 台，模型曲线 + 实测点
# =====================================================================
fig, axes = plt.subplots(1, 3, figsize=(6.6, 2.42), sharey=True)
fig.subplots_adjust(bottom=0.32, wspace=0.12)
betas = np.linspace(0.46, 0.66, 400)
for ax, npod, title in zip(axes, (2, 4, 8),
                           ('(a) eight servers', '(b) sixteen servers',
                            '(c) thirty-two servers')):
    uC = U_C[npod]
    l1, = ax.plot(betas, [retention_model(b, F_OBL, uC) for b in betas],
                  color=C_OBL, lw=1.3)
    l2, = ax.plot(betas, [retention_model(b, F_ADA, uC) for b in betas],
                  color=C_ADA, lw=1.3)
    for pol, color, dx in (('obl', C_OBL, -0.004), ('ada', C_ADA, 0.004)):
        xs, ys, es = [], [], []
        for beta in (0.50, 0.52, 0.54, 0.55, 0.56, 0.60):
            n, ro, ra, gp, hh = cell(npod, beta)
            if n == 0:
                continue
            m, s = ro if pol == 'obl' else ra
            xs.append(beta + dx); ys.append(m); es.append(s)
        ax.errorbar(xs, ys, yerr=es, fmt='o', color=color, mfc='white',
                    mec=color, capsize=2, elinewidth=0.8, zorder=4)
    b1, b2 = onset(F_OBL, uC), onset(F_ADA, uC)
    ax.axvline(b1, color=C_OBL, ls=':', lw=0.7)
    ax.axvline(b2, color=C_ADA, ls=':', lw=0.7)
    ax.text(b1 - 0.003, 0.805, f'{b1:.3f}', rotation=90, fontsize=6.5,
            color=C_OBL, ha='right', va='bottom')
    ax.text(b2 + 0.012, 0.788, f'{b2:.3f}', rotation=90, fontsize=6.5,
            color=C_ADA, ha='left', va='bottom')
    ax.set_xlim(0.46, 0.66); ax.set_ylim(0.78, 1.02)
    ax.set_xlabel(r'cross-pod fraction $\beta$')
    ax.set_title(title, loc='left')
    ax.grid(alpha=0.18, lw=0.5)
axes[0].set_ylabel(r'retention $r=M_1/M_0$')
from matplotlib.lines import Line2D
handles = [Line2D([], [], color=C_OBL, lw=1.3),
           Line2D([], [], color=C_ADA, lw=1.3),
           Line2D([], [], color=C_OBL, ls='none', marker='o', mfc='white', mec=C_OBL, mew=0.8),
           Line2D([], [], color=C_ADA, ls='none', marker='o', mfc='white', mec=C_ADA, mew=0.8),
           Line2D([], [], color='0.4', ls=':', lw=0.9)]
labels = [r'model $r_{\mathrm{obl}}$', r'model $r_{\mathrm{ada}}$',
          r'measured $r_{\mathrm{obl}}$', r'measured $r_{\mathrm{ada}}$',
          'predicted onset']
fig.legend(handles, labels, loc='lower center', ncol=5, frameon=False,
           bbox_to_anchor=(0.5, -0.02), handlelength=1.8, columnspacing=1.2,
           handletextpad=0.5)
fig.savefig(f'{OUT}/retention-vs-beta.pdf')
fig.savefig(f'{OUT}/retention-vs-beta.png', dpi=200)
plt.close(fig)

# =====================================================================
# 图 2：保留率与策略差随残量比 d（16 台）
# =====================================================================
fig, axes = plt.subplots(1, 2, figsize=(5.6, 2.2))
ds, ro, ro_sd, ra, ra_sd, gap, gap_sd, ns = [], [], [], [], [], [], [], []
for d in (0.9, 0.8, 0.6):
    n, r1, r2, g, hh = cell(4, 0.60, d)
    if n == 0:
        continue
    ds.append(d); ns.append(n)
    ro.append(r1[0]); ro_sd.append(r1[1])
    ra.append(r2[0]); ra_sd.append(r2[1])
    gap.append(g[0]); gap_sd.append(g[1])
ax = axes[0]
dd = np.linspace(0.55, 0.95, 200)
ax.plot(dd, 1.04 * dd, color='0.45', ls='--', lw=0.9, label=r'$1.04\,d$')
ax.plot([0.55, 0.95], [0.957, 0.957], color=C_ADA, ls='--', lw=0.9,
        label=r'$0.96$ (adaptive)')
ax.errorbar(ds, ro, yerr=ro_sd, fmt='o', color=C_OBL, mfc='white', mec=C_OBL,
            capsize=2, elinewidth=0.8, label=r'$r_{\mathrm{obl}}$')
ax.errorbar(ds, ra, yerr=ra_sd, fmt='s', color=C_ADA, mfc='white', mec=C_ADA,
            capsize=2, elinewidth=0.8, label=r'$r_{\mathrm{ada}}$')
ax.set_xlabel(r'residual ratio $d$'); ax.set_ylabel(r'retention $r$')
ax.set_xlim(0.55, 0.95); ax.set_ylim(0.55, 1.02); ax.grid(alpha=0.18, lw=0.5)
ax.set_title('(a) retention', loc='left')
ax.legend(loc='lower right', frameon=False, handlelength=1.6, borderpad=0.2)
ax = axes[1]
ax.errorbar(ds, gap, yerr=gap_sd, fmt='D', color='k', mfc='white', mec='k',
            capsize=2, elinewidth=0.8)
ax.set_xlabel(r'residual ratio $d$'); ax.set_ylabel('policy gap (%)')
ax.set_xlim(0.55, 0.95); ax.set_ylim(-2, 58); ax.grid(alpha=0.18, lw=0.5)
ax.set_title('(b) policy gap', loc='left')
fig.savefig(f'{OUT}/depth.pdf'); fig.savefig(f'{OUT}/depth.png', dpi=200)
plt.close(fig)

# =====================================================================
# 图 3：健康拐点与策略差随规模
# =====================================================================
fig, axes = plt.subplots(1, 2, figsize=(5.6, 2.15))
servers = [8, 16, 32]
xs = np.arange(3)
rho, rho_sd, gaps, gaps_sd, ns3 = [], [], [], [], []
for npod in (2, 4, 8):
    n, r1, r2, g, hh = cell(npod, 0.60)
    ns3.append(n)
    rho.append(hh[0]); rho_sd.append(hh[1])
    gaps.append(g[0]); gaps_sd.append(g[1])
ax = axes[0]
ax.errorbar(xs, rho, yerr=rho_sd, fmt='o-', color='k', capsize=2,
            elinewidth=0.8, mfc='white', mec='k')
for x, y in zip(xs, rho):
    dx, ha = (4, 'left') if x < 2 else (-7, 'right')
    ax.annotate(f'{y + 1e-9:.3f}', (x, y), textcoords='offset points', xytext=(dx, 7),
                fontsize=7, ha=ha)
ax.set_xticks(xs); ax.set_xticklabels([str(s) for s in servers])
ax.set_xlabel('servers'); ax.set_ylabel(r'healthy knee $\rho_h$')
ax.set_xlim(-0.4, 2.4); ax.set_ylim(0.70, 1.0); ax.grid(alpha=0.18, lw=0.5)
ax.set_title(r'(a) absolute capacity ($u_C$)', loc='left')
ax = axes[1]
ax.axhspan(15, 18.5, color='0.88', zorder=0, lw=0)
ax.errorbar(xs, gaps, yerr=gaps_sd, fmt='D-', color=C_OBL, capsize=2,
            elinewidth=0.8, mfc='white', mec=C_OBL)
ax.set_xticks(xs); ax.set_xticklabels([str(s) for s in servers])
ax.set_xlabel('servers'); ax.set_ylabel('policy gap (%)')
ax.set_xlim(-0.4, 2.4); ax.set_ylim(10, 22); ax.grid(alpha=0.18, lw=0.5)
ax.text(0.03, 0.92, r'$15$--$18.5\%$', transform=ax.transAxes, ha='left',
        va='top', fontsize=6.5, color='0.35')
ax.set_title('(b) relative penalty', loc='left')
fig.savefig(f'{OUT}/scale.pdf'); fig.savefig(f'{OUT}/scale.png', dpi=200)
plt.close(fig)

# =====================================================================
# 图 4：健康态响应时间随归一化负载（三规模）
# =====================================================================
fig, axes = plt.subplots(1, 2, figsize=(5.6, 2.25), sharex=True)
styles = {2: ('o', '-', '0.15'), 4: ('s', '-', C_ADA), 8: ('^', '-', C_OBL)}
for ax, key, ylab, title in ((axes[0], 'rctMean', 'mean (ms)', '(a) mean, ms'),
                             (axes[1], 'rctP95', 'p95 (ms)', '(b) 95th percentile, ms')):
    for npod in (2, 4, 8):
        rows = []
        for r in recs:
            if r['scale']['nPod'] != npod or abs(r['beta'] - 0.6) > 1e-9:
                continue
            if abs(r['scale']['degrade'] - 0.8) > 1e-9:
                continue
            rows += r['healthy'].get('rows', [])
        by_rho = {}
        for row in rows:
            by_rho.setdefault(round(row['rho'], 3), []).append(row[key])
        rr = sorted(by_rho)
        yy = [np.mean(by_rho[x]) * 1000 for x in rr]
        yy_sd = [(np.std(by_rho[x], ddof=1) * 1000 if len(by_rho[x]) > 1 else 0) for x in rr]
        mk, ls, col = styles[npod]
        ax.errorbar(rr, yy, yerr=yy_sd, fmt=mk + ls, color=col, mfc='white',
                    mec=col, capsize=1.5, elinewidth=0.6, lw=1.0,
                    label=f'{npod*4} servers')
    ax.set_xlabel(r'normalised load $\rho$')
    ax.set_title(title, loc='left'); ax.grid(alpha=0.18, lw=0.5)
axes[0].set_ylabel('response time (ms)')
axes[1].set_ylabel('')
axes[0].legend(loc='upper left', frameon=False, handlelength=1.6, borderpad=0.2)
fig.savefig(f'{OUT}/tails.pdf'); fig.savefig(f'{OUT}/tails.png', dpi=200)
plt.close(fig)

# 打印图里用到的数字，便于与正文核对
print('--- 图 1/3 数据点 ---')
for npod in (2, 4, 8):
    for beta in (0.5, 0.55, 0.6):
        n, ro, ra, g, hh = cell(npod, beta)
        print(f'nPod={npod} beta={beta}: n={n} r_obl={ro[0]:.4f}±{ro[1]:.4f} '
              f'r_ada={ra[0]:.4f}±{ra[1]:.4f} gap={g[0]:.1f}±{g[1]:.1f} rho_h={hh[0]:.4f}±{hh[1]:.4f}')
print('--- 模型预测（min 比值）---')
for npod in (2, 4, 8):
    for beta in (0.5, 0.55, 0.6):
        print(f'nPod={npod} beta={beta}: pred_obl={retention_model(beta, F_OBL, U_C[npod]):.4f} '
              f'pred_ada={retention_model(beta, F_ADA, U_C[npod]):.4f} '
              f'onset_obl={onset(F_OBL, U_C[npod]):.4f} onset_ada={onset(F_ADA, U_C[npod]):.4f}')
print('figs written to', OUT)

