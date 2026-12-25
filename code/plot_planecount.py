"""图 6：knee(k) 随同时受载的平面数下降（16 台、beta=0.60、d=0.8 口径）。

图中文字与公式由 LaTeX PGF 后端（pdflatex + text.usetex）直接排印，
使用模板正文同源的 Computer Modern 字体。
"""
import json
import os

import matplotlib
matplotlib.use("pgf")
import matplotlib.pyplot as plt
import numpy as np

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
DATA = os.path.join(BASE, "data")
OUT = os.path.join(BASE, "figs")
os.makedirs(OUT, exist_ok=True)

plt.rcParams.update({
    "pgf.texsystem": "pdflatex",
    "text.usetex": True,
    "font.family": "serif",
    "font.size": 8.5,
    "axes.titlesize": 8,
    "legend.fontsize": 7,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7.5,
    "lines.linewidth": 1.2,
    "lines.markersize": 4,
    "axes.linewidth": 0.7,
    "xtick.major.width": 0.7,
    "ytick.major.width": 0.7,
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.02,
})

data = json.load(open(os.path.join(DATA, "knee_k.json"), encoding="utf-8"))
ks = list(range(1, 9))
means, lo, hi, seedmeans = [], [], [], []
for k in ks:
    vals = [v[2] for v in data[str(k)]]
    means.append(float(np.mean(vals)))
    lo.append(float(np.min(vals)))
    hi.append(float(np.max(vals)))
    per = []
    for s in (1, 2, 3):
        sval = [v[2] for v in data[str(k)] if v[0] == s]
        if sval:
            per.append(float(np.mean(sval)))
    seedmeans.append(per)

fig, ax = plt.subplots(figsize=(3.35, 2.35))
ax.fill_between(ks, lo, hi, color="0.85", lw=0, zorder=1,
                label="range over subsets")
ax.plot(ks, means, "-o", color="#1f4e79", zorder=3, label="mean over subsets")
for i, s in enumerate(("s1", "s2", "s3")):
    ax.plot(ks, [m[i] for m in seedmeans], ls="none", marker="o", ms=2.6,
            mfc="none", mec="0.45", mew=0.7, zorder=4,
            label="seeds" if i == 0 else None)
ax.axhline(means[-1], color="#b03a2e", ls=":", lw=0.9, zorder=2,
           label=r"$k=8$: %.3f" % means[-1])
ax.annotate(r"$k=1$: %.3f" % means[0], (2.1, means[0] + 0.006),
            fontsize=7, color="#1f4e79")
ax.annotate(r"ratio $%.3f$" % (means[0] / means[-1]), (4.6, 0.906),
            fontsize=7, color="0.25")
ax.set_xlabel("planes carrying the request")
ax.set_ylabel(r"knee $\rho$ (on-time $=0.95$)")
ax.set_xticks(ks)
ax.set_xlim(0.7, 8.3)
ax.set_ylim(0.86, 0.99)
ax.grid(alpha=0.18, lw=0.5)
ax.legend(loc="upper right", frameon=False, handlelength=1.6)
fig.savefig(os.path.join(OUT, "plane-count.pdf"))
fig.savefig(os.path.join(OUT, "plane-count.png"), dpi=220)
print("means", [round(m, 4) for m in means])
print("ratio", round(means[0] / means[-1], 4))
