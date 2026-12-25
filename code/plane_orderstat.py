"""knee(k)：把请求响应时间看成"8 块平面分块时间的最大值"，
用平面子集 k=1..8 重算准时率与拐点，检验 §7 的序统计论证。

口径：deadline 0.5 s；tag 只用 healthy 全网格；逐种子配对；
子集枚举 C(8,k)，报对数均值与极差；k=8 的单子集必须与记录里的 knee 完全一致。
"""
import itertools
import json
import os

BASE = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PARTS = os.path.join(BASE, "partlogs")
DL = 0.5
THRESH = 0.95
NDIR = 0.04  # 与 stage3_scale.py 的 0.5 档 THRESH 一致（见 jsonl 打印）


def parse(path):
    """-> list of (nparts, [ (finish - t0) ... ])"""
    reqs = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            s = line.split()
            if len(s) < 5:
                continue
            t0 = float(s[1])
            nparts = int(s[3])
            tail = s[5:]
            if nparts == 1:
                fin = float(tail[1])
                reqs.append((1, [fin - t0]))
            else:
                # 每个平面三列：plane tFinish bytes
                d = [float(tail[i + 1]) - t0 for i in range(0, len(tail), 3)]
                reqs.append((nparts, d))
    return reqs


def ontime(reqs, subset):
    n = len(reqs)
    ok = 0
    for nparts, d in reqs:
        if nparts == 1:
            rct = d[0]
        else:
            cand = [d[p] for p in subset if p < len(d)]
            rct = max(cand) if cand else d[0]
        if rct <= DL:
            ok += 1
    return ok / n


def knee(pts):
    pts = sorted(pts)
    if pts[0][1] < THRESH:
        return pts[0][0], "below-grid"
    if pts[-1][1] >= THRESH:
        return pts[-1][0], "above-grid"
    for (r0, f0), (r1, f1) in zip(pts, pts[1:]):
        if f0 >= THRESH > f1:
            t = (f0 - THRESH) / (f0 - f1)
            return r0 + t * (r1 - r0), "ok"
    return None, "no-cross"


def main():
    recs = [json.loads(l) for l in open(os.path.join(BASE, "data", "stage3_parts_healthy.jsonl"),
                                        encoding="utf-8") if l.strip()]
    for rec in recs:
        rec["_rows"] = {}
        for row in rec["healthy"]["rows"]:
            rec["_rows"][round(row["rho"], 4)] = row
    print("记录：", [(r["seed"], r["healthy"]["knee"]["0.5"]) for r in recs])

    out = {}
    for k in range(1, 9):
        subsets = list(itertools.combinations(range(8), k))
        per_seed = []
        for rec in recs:
            seed = rec["seed"]
            grid = [round(row["rho"], 4) for row in rec["healthy"]["rows"]]
            vals = []
            for S in subsets:
                pts = []
                for rho in grid:
                    p = os.path.join(PARTS, "npod4_b060_s%d_obl_f0_r%.4f.txt" % (seed, rho))
                    reqs = _cache.setdefault(p, parse(p))
                    pts.append((rho, ontime(reqs, S)))
                kn, tag = knee(pts)
                if kn is not None:
                    vals.append((kn, tag))
            per_seed.append((sorted(v[0] for v in vals), vals))
            print("  k=%d seed=%d: %d 子集，knee 中位 %.4f  范围 [%.4f, %.4f]"
                  % (k, seed, len(vals), sorted(v[0] for v in vals)[len(vals) // 2],
                     min(v[0] for v in vals), max(v[0] for v in vals)))
        out[k] = per_seed
    dump = {str(k): [[recs[i]["seed"], j, v[0]] for i, s in enumerate(out[k])
                     for j, v in enumerate(s[1])] for k in out}
    json.dump(dump, open(os.path.join(BASE, "data", "knee_k.json"), "w"), indent=0)
    print()
    print("%-3s %-28s %-10s %-10s" % ("k", "C(8,k)", "knee(mean over seeds)", "range"))
    for k in range(1, 9):
        means = [sum(s[0]) / len(s[0]) for s in out[k]]
        m = sum(means) / len(means)
        lo = min(s[0][0] for s in out[k])
        hi = max(s[0][-1] for s in out[k])
        print("%-3d %-28d %-10.4f [%.4f, %.4f]" % (k, len(out[k][0][1]), m, lo, hi))


_cache = {}
if __name__ == "__main__":
    main()
