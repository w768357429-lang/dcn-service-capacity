# -*- coding: utf-8 -*-
"""Two-plane degradation check at sixteen servers (beta = 0.60, d = 0.80).

Reads data/stage3_k2_npod4.jsonl (k = 2, seeds 1-3) and the matching k = 1
records in data/stage3_npod4.jsonl, and prints the knees and seed-paired
retentions reported in Section 5.4. Standard deviations are sample SDs.
"""
import json
import math
import os

D = os.path.abspath(os.environ.get(
    "REPRO_DATA",
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")))


def load(name):
    with open(os.path.join(D, name), encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def knee(rec, path=("knee",)):
    cur = rec
    for key in path:
        cur = cur[key]
    cell = cur["0.5"]
    assert cell["tag"] == "ok", (rec.get("tag"), cell)
    return cell["rho"]


def mean_sd(xs):
    m = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
    return m, sd


k2 = load("stage3_k2_npod4.jsonl")
base = [r for r in load("stage3_npod4.jsonl")
        if r["beta"] == 0.6 and r["seed"] in (1, 2, 3)]
healthy = {r["seed"]: knee(r["healthy"]) for r in base}
seeds = sorted(healthy)
print("healthy seeds 1-3:", " ".join("%.4f" % healthy[s] for s in seeds))

for pol in ("oblivious", "adaptive"):
    rows2 = sorted((r for r in k2 if r["policy"] == pol),
                   key=lambda r: r["seed"])
    rows1 = sorted(base, key=lambda r: r["seed"])
    k2_vals = [knee(r) for r in rows2]
    k1_vals = [knee(r["degraded"][pol]) for r in rows1]
    ret2 = [v / healthy[r["seed"]] for v, r in zip(k2_vals, rows2)]
    ret1 = [v / healthy[r["seed"]] for v, r in zip(k1_vals, rows1)]
    mk2, sk2 = mean_sd(k2_vals)
    mr2, sr2 = mean_sd(ret2)
    mr1, sr1 = mean_sd(ret1)
    print("%-9s k=2 knee %.3f+-%.3f  retention %.3f+-%.3f" %
          (pol, mk2, sk2, mr2, sr2))
    print("%-9s k=1 retention %.3f+-%.3f  delta(k2-k1) %+.4f" %
          (pol, mr1, sr1, mr2 - mr1))