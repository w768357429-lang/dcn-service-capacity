#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generic grid driver for the N3 ns-3 validation runs (checkpointed).

Usage: python3 ext_driver.py spec.json

Writes one JSON line per config to spec["out"]. Complete configs are
checkpointed as soon as they finish, and re-running the same command skips
configs whose record is already present in the output file.
"""
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import threading
import time

DEF_BIN = os.environ.get(
    "DCN_BIN",
    os.path.expanduser("~/ns-allinone-3.37/ns-3.37/build/scratch/ns3.37-dcn-degraded-optimized"),
)
BIN = DEF_BIN
REQ_MBIT = 2.0 * 1.048576 * 8
THRESH = 0.95
DEADLINES = [0.1, 0.25, 0.5, 1.0, 2.0]


def lam_healthy(cfg):
    nsrv = cfg["nPod"] * cfg["srvPerPod"]
    b = min(cfg["nPod"] * cfg["planes"] * cfg["uplinkMbps"],
            nsrv * cfg["planes"] * cfg["accessMbps"])
    l = nsrv * cfg["localMbps"]
    return min(b / cfg["beta"], l / (1.0 - cfg["beta"])) / REQ_MBIT


def run_point(cfg, rho, t_end, t_measure, deadline, binary=None, trace_file=None):
    lam = round(rho * lam_healthy(cfg), 1)
    cmd = [binary or BIN,
           "--policy=%s" % cfg["policy"],
           "--nPod=%d" % cfg["nPod"],
           "--srvPerPod=%d" % cfg["srvPerPod"],
           "--planes=%d" % cfg["planes"],
           "--accessRate=%gMbps" % cfg["accessMbps"],
           "--uplinkRate=%gMbps" % cfg["uplinkMbps"],
           "--localRate=%gMbps" % cfg["localMbps"],
           "--sndBufKB=%d" % cfg["bufKB"],
           "--rcvBufKB=%d" % cfg["bufKB"],
           "--beta=%s" % cfg["beta"],
           "--failed=%d" % cfg["failed"],
           "--degrade=%g" % cfg["degrade"],
           "--seed=%d" % cfg["seed"],
           "--lam=%s" % lam,
           "--tEnd=%s" % t_end,
           "--tMeasure=%s" % t_measure,
           "--deadline=%s" % deadline]
    if cfg.get("partLog"):
        cmd.append("--partLog=%s" % cfg["partLog"])
    if trace_file or cfg.get("traceFile"):
        cmd.append("--traceFile=%s" % (trace_file or cfg["traceFile"]))
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired:
        return {"rho": round(rho, 4), "lam": lam, "error": "timeout"}
    out = p.stdout
    i = out.find("{")
    if i < 0:
        return {"rho": round(rho, 4), "lam": lam, "error": "no-result",
                "stderr": p.stderr[-400:]}
    try:
        res = json.loads(out[i:out.rfind("}") + 1])
    except Exception as e:  # noqa
        return {"rho": round(rho, 4), "lam": lam, "error": "parse:%s" % e}
    res["rho"] = round(rho, 4)
    res["lam"] = lam
    res["wallSec"] = round(time.time() - t0, 2)
    return res


def knee_from_rows(rows, dl_index):
    pts = sorted((r["rho"], r["ontime"][dl_index]) for r in rows
                 if isinstance(r.get("ontime"), list) and "rho" in r)
    if not pts:
        return None, "empty"
    if pts[0][1] < THRESH:
        return pts[0][0], "below-grid"
    if pts[-1][1] >= THRESH:
        return pts[-1][0], "above-grid"
    for (r0, f0), (r1, f1) in zip(pts, pts[1:]):
        if f0 >= THRESH > f1:
            if f0 == f1:
                return r0, "ok"
            t = (f0 - THRESH) / (f0 - f1)
            return round(r0 + t * (r1 - r0), 4), "ok"
    return None, "no-cross"


def cfg_key(cfg):
    return (cfg.get("tag", ""), cfg["nPod"], cfg["srvPerPod"], cfg["planes"],
            cfg["beta"], cfg["seed"], cfg["policy"], cfg["failed"],
            cfg["degrade"], cfg["accessMbps"], cfg["uplinkMbps"],
            cfg["localMbps"], cfg["bufKB"])


def make_record(cfg, rows):
    rows = sorted(rows, key=lambda r: r["rho"])
    rec = {
        "tag": cfg.get("tag", ""),
        "scale": {"nPod": cfg["nPod"], "srvPerPod": cfg["srvPerPod"],
                  "planes": cfg["planes"], "nSrv": cfg["nPod"] * cfg["srvPerPod"],
                  "bufKB": cfg["bufKB"], "accessMbps": cfg["accessMbps"],
                  "uplinkMbps": cfg["uplinkMbps"], "localMbps": cfg["localMbps"],
                  "degrade": cfg["degrade"], "failed": cfg["failed"]},
        "beta": cfg["beta"], "seed": cfg["seed"], "policy": cfg["policy"],
        "lamHealthy": round(lam_healthy(cfg), 3),
        "grid": [r["rho"] for r in rows],
        "rows": rows,
    }
    knees = {}
    for i, dl in enumerate(DEADLINES):
        k, tag = knee_from_rows(rows, i)
        knees[str(dl)] = {"rho": k, "tag": tag}
    rec["knee"] = knees
    rec["wallSec"] = round(sum(r.get("wallSec", 0) for r in rows), 1)
    return rec


def main():
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out = spec["out"]
    parallel = int(spec.get("parallel", 4))
    t_end = spec.get("tEnd", 3.0)
    t_measure = spec.get("tMeasure", 1.5)
    deadline = spec.get("deadline", 0.5)
    binary = spec.get("binary", DEF_BIN)
    trace_file = spec.get("traceFile", "")
    configs = spec["configs"]
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)

    # Resume: load complete configs already checkpointed.
    records = {}
    if os.path.exists(out):
        with open(out, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                c = rec.get("scale", {})
                key = (rec.get("tag", ""), c.get("nPod"), c.get("srvPerPod"),
                       c.get("planes"), rec.get("beta"), rec.get("seed"),
                       rec.get("policy"), c.get("failed"), c.get("degrade"),
                       c.get("accessMbps"), c.get("uplinkMbps"),
                       c.get("localMbps"), c.get("bufKB"))
                # only load configs still requested by this spec
                for cfg in configs:
                    if cfg_key(cfg) == key:
                        records[key] = rec
                        break

    tasks = []
    results = {}
    for ci, cfg in enumerate(configs):
        key = cfg_key(cfg)
        if key in records:
            continue
        results[ci] = []
        for rho in cfg["rhos"]:
            tasks.append((ci, cfg, key, rho))

    missing_cfg = len([ci for ci in results])
    print("resume: %d configs already done, %d configs / %d sims to run" %
          (len(configs) - missing_cfg, missing_cfg, len(tasks)), flush=True)

    def flush():
        tmp = out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for cfg in configs:
                key = cfg_key(cfg)
                rec = records.get(key)
                if rec is None and key in [cfg_key(c) for c in configs]:
                    # incomplete config not written
                    continue
                if rec is not None:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, out)

    written = set()
    done = 0
    t0 = time.time()
    need_per_cfg = {}
    for ci, cfg, key, rho in tasks:
        need_per_cfg[ci] = need_per_cfg.get(ci, 0) + 1
    finished_per_cfg = {}
    remaining_per_cfg = dict(need_per_cfg)
    lock = threading.Lock()

    with cf.ThreadPoolExecutor(max_workers=parallel) as ex:
        futs = {ex.submit(run_point, cfg, rho, t_end, t_measure, deadline,
                         binary, trace_file): (ci, cfg, key, rho)
                for ci, cfg, key, rho in tasks}
        for fut in cf.as_completed(futs):
            ci, cfg, key, rho = futs[fut]
            res = fut.result()
            with lock:
                results[ci].append(res)
                done += 1
                remaining_per_cfg[ci] -= 1
                if done % 10 == 0 or done == len(tasks):
                    print("progress %d/%d  elapsed %.0fs" % (done, len(tasks), time.time() - t0),
                          flush=True)
                if remaining_per_cfg[ci] == 0:
                    rec = make_record(cfg, results[ci])
                    records[key] = rec
                    flush()
                    print("checkpoint %s (seed %s) %d/%d configs saved" %
                          (cfg.get("tag", ""), cfg["seed"], len(records), len(configs)),
                          flush=True)

    flush()
    print("wrote", out, "configs", len(configs), "sims", len(tasks),
          "elapsed %.0fs" % (time.time() - t0), flush=True)


if __name__ == "__main__":
    main()