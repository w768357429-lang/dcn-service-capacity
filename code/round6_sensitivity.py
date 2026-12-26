#!/usr/bin/env python3
"""Summarise round-6 robustness runs at 16 servers, beta=0.60, d=0.80.

Inputs:
  ../data/stage3_npod4.jsonl             legacy six-seed sweep (original allocator)
  ../data/round6/round_s{1,2,3}.json     corrected largest-remainder allocator, estDelta=0
  ../data/round6/est_m05_s{1,2,3}.json   corrected allocator, estimated d biased by -0.05
  ../data/round6/est_p05_s{1,2,3}.json   corrected allocator, estimated d biased by +0.05
"""
import json
import math
import os

DATA = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data"))
R6 = os.path.join(DATA, "round6")


def mean_sd(xs):
    m = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) if len(xs) > 1 else 0.0
    return m, sd


def legacy(seeds=(1, 2, 3)):
    out = {}
    path = os.path.join(DATA, "stage3_npod4.jsonl")
    for line in open(path, encoding="utf-8"):
        r = json.loads(line)
        sc = r.get("scale", {})
        if (sc.get("nPod") == 4 and abs(r.get("beta", -1) - 0.60) < 1e-9
                and abs(sc.get("degrade", 0.8) - 0.8) < 1e-9
                and r.get("seed") in seeds):
            h = r["healthy"]["knee"]["0.5"]["rho"]
            ok = r["degraded"]["oblivious"]["knee"]["0.5"]["rho"]
            ak = r["degraded"]["adaptive"]["knee"]["0.5"]["rho"]
            out[r["seed"]] = (h, ok, ak)
    return out


def load_job(name):
    p = os.path.join(R6, name + ".json")
    if not os.path.exists(p):
        raise FileNotFoundError(p)
    r = json.load(open(p, encoding="utf-8"))
    k = r["knee"]
    if k.get("tag") != "ok" or k.get("rho") is None:
        raise RuntimeError("unusable knee for %s: %r" % (name, k))
    return float(k["rho"])


def row(seed, h, ok, ak):
    r_obl = ok / h
    r_ada = ak / h
    gap = (r_ada - r_obl) / r_obl * 100.0
    return r_obl, r_ada, gap


def main():
    base = legacy()
    seeds = sorted(base)
    res = {}
    raw = {}
    for s in seeds:
        h, ok, ak = base[s]
        r_obl, r_ada, gap = row(s, h, ok, ak)
        raw[s] = {"healthy": h, "knee_obl": ok, "knee_ada": ak,
                  "r_obl": r_obl, "r_ada": r_ada, "gap": gap}
        for tag, job in [("round", "round_s%d" % s),
                         ("m05", "est_m05_s%d" % s),
                         ("p05", "est_p05_s%d" % s)]:
            k = load_job(job)
            rr_obl, rr_ada, gg = row(s, h, ok, k)
            raw[s][tag + "_knee_ada"] = k
            raw[s][tag + "_r_ada"] = rr_ada
            raw[s][tag + "_gap"] = gg

    def agg(key):
        vals = [raw[s][key] for s in seeds]
        m, sd = mean_sd(vals)
        return m, sd

    print("16 servers, beta=0.60, d=0.80; seeds", seeds)
    print("%-14s %10s %10s %10s" % ("setting", "r_ada", "gap%", "delta_gap"))
    base_gap_m, base_gap_sd = agg("gap")
    for tag, label in [("", "legacy round"), ("round", "largest-rem"),
                       ("m05", "estDelta=-.05"), ("p05", "estDelta=+.05")]:
        prefix = "" if tag == "" else tag + "_"
        ra_m, ra_sd = agg(prefix + "r_ada")
        g_m, g_sd = agg(prefix + "gap")
        print("%-14s %5.3f±%.3f %5.2f±%.2f %+6.2f" %
              (label, ra_m, ra_sd, g_m, g_sd, g_m - base_gap_m))
    print("\nper seed (r_ada, gap%):")
    for s in seeds:
        print(" seed %d legacy %.4f %.2f | round %.4f %.2f | m05 %.4f %.2f | p05 %.4f %.2f" %
              (s, raw[s]["r_ada"], raw[s]["gap"], raw[s]["round_r_ada"], raw[s]["round_gap"],
               raw[s]["m05_r_ada"], raw[s]["m05_gap"], raw[s]["p05_r_ada"], raw[s]["p05_gap"]))

    delta_round = mean_sd([raw[s]["round_gap"] - raw[s]["gap"] for s in seeds])
    delta_m05 = mean_sd([raw[s]["m05_gap"] - raw[s]["round_gap"] for s in seeds])
    delta_p05 = mean_sd([raw[s]["p05_gap"] - raw[s]["round_gap"] for s in seeds])
    print("\npaired changes (points):")
    print(" largest-remainder minus legacy: %+.2f ± %.2f" % delta_round)
    print(" estDelta=-0.05 minus corrected: %+.2f ± %.2f" % delta_m05)
    print(" estDelta=+0.05 minus corrected: %+.2f ± %.2f" % delta_p05)

    summary = {
        "nPod": 4, "beta": 0.60, "degrade": 0.80, "seeds": seeds,
        "legacy": {"gap_mean": base_gap_m, "gap_sd": base_gap_sd},
        "largest_remainder": {"gap_mean": agg("round_gap")[0], "gap_sd": agg("round_gap")[1],
                              "r_ada_mean": agg("round_r_ada")[0], "r_ada_sd": agg("round_r_ada")[1],
                              "delta_vs_legacy": delta_round[0], "delta_sd": delta_round[1]},
        "est_m05": {"gap_mean": agg("m05_gap")[0], "gap_sd": agg("m05_gap")[1],
                    "r_ada_mean": agg("m05_r_ada")[0], "r_ada_sd": agg("m05_r_ada")[1],
                    "delta_vs_corrected": delta_m05[0], "delta_sd": delta_m05[1]},
        "est_p05": {"gap_mean": agg("p05_gap")[0], "gap_sd": agg("p05_gap")[1],
                    "r_ada_mean": agg("p05_r_ada")[0], "r_ada_sd": agg("p05_r_ada")[1],
                    "delta_vs_corrected": delta_p05[0], "delta_sd": delta_p05[1]},
        "per_seed": raw,
    }
    out = os.path.join(DATA, "round6_sensitivity.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print("\nwrote", out)


if __name__ == "__main__":
    main()