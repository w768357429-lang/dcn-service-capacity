#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段三：规模扩展（按 pod 扩）下的尺度不变性检验。

用法: stage3_scale.py <beta> <seed> <out.jsonl>

环境变量:
  STAGE3_NPOD     pods 数（默认 4 -> 16 台服务器）
  STAGE3_SRV      每 pod 服务器数（默认 4）
  STAGE3_PLANES   平面数（默认 8）
  STAGE3_BUFKB    TCP 收发缓冲 KB（默认 512）
  STAGE3_LAMCAP   lambda 上限（内存保护，默认按 nPod 线性外推）
  STAGE3_RHO_LO / STAGE3_RHO_HI / STAGE3_NGRID   rho 网格
  DCN_BIN         模拟器二进制路径（默认 ~/ns-allinone-3.37/ns-3.37/build/scratch/ns3.37-dcn-degraded-optimized）

设计沿用 stage2_beta.py：
  1) 健康网格只跑一次（健康拐点与策略无关）
  2) 降级态先在健康拐点下方探测，若与健康态逐位相同且准时率达标则跳过整张网格
  3) 每次运行输出 5 档 deadline 的准时率

尺度不变性预测（按 pod 扩，srvPerPod 不变）：
  每服务器跨 pod 容量 = P * min(access, uplink/srvPerPod) = 8 * 75 = 600 Mbps，与 nPod 无关
  B_agg = min(nPod*P*uplink, nSrv*P*access) = 2400*nPod
  L_agg = nSrv*local                          = 2400*nPod
  => beta* = 0.500、beta_eff = 0.588、归一化拐点 rho_h/rho_obl/rho_ada 全部与 nPod 无关
  只有 lam_healthy(beta) 随 nPod 线性增长；rho = lam / lam_healthy(beta) 口径不变。
"""
import json
import os
import subprocess
import sys
import time

BIN = os.environ.get(
    "DCN_BIN",
    os.path.expanduser("~/ns-allinone-3.37/ns-3.37/build/scratch/ns3.37-dcn-degraded-optimized"),
)
DEADLINE_MAIN = 0.5
T_END = 3.0
T_MEASURE = 1.5
THRESH = 0.95

NPOD = int(os.environ.get("STAGE3_NPOD", "4"))
SRV_PER_POD = int(os.environ.get("STAGE3_SRV", "4"))
PLANES = int(os.environ.get("STAGE3_PLANES", "8"))
BUF_KB = int(os.environ.get("STAGE3_BUFKB", "512"))

# 2026-12-12：ACCESS 改为可配置，用于判定瓶颈资源的对照实验（accessRate 100 -> 200 Mbps）。
# 注意 B_AGG = min(NPOD*P*UPLINK, NSRV*P*ACCESS)，nPod=2 时 4800 vs 12800 取 4800，
# 所以提高 ACCESS 不改变 lam_healthy(beta)，rho 口径不变，实验可比。
ACCESS = float(os.environ.get("STAGE3_ACCESS", "100.0"))
UPLINK, LOCAL = 300.0, 600.0

# 2026-12-12：产物残留容量比改为可配置（默认 0.8，与阶段二/三全部基线一致）。
# 用于降级幅度敏感性：degrade=0.6（更重）与 0.9（更轻），nPod=4、beta=0.60。
DEGRADE = float(os.environ.get("STAGE3_DEGRADE", "0.8"))

# 跳过健康态网格：用于"健康态已有数据、只需补降级态"的场景
# （降级幅度敏感性、nPod=8 固定网格降级探针）。
# 跳过时 healthy 置空、knee_h 为空，不写 probe 比对分支。
SKIP_HEALTHY = os.environ.get("STAGE3_SKIP_HEALTHY", "0") == "1"

# 2026-12-13：逐平面 part 完成时间日志目录（空 = 不开）。
# 文件名由 (nPod, beta, seed, policy, failed, rho) 唯一确定，分析脚本可反推路径。
PARTLOG_DIR = os.environ.get("STAGE3_PARTLOG_DIR", "")
REQ_MBIT = 2.0 * 1.048576 * 8
NSRV = NPOD * SRV_PER_POD
B_AGG = min(NPOD * PLANES * UPLINK, NSRV * PLANES * ACCESS)
L_AGG = NSRV * LOCAL

# 内存保护：8 台(nPod=2)时 490 req/s 已逼近 5 GB 虚拟机上限。
# 预检实测（2026-12-11）：内存由并发 socket 数主导，而并发 ∝ lam ∝ nPod；
# TCP 缓冲 512 KB -> 256 KB 只省 16 MB（2872 -> 2856 MB），降缓冲无效。
# nPod=4 实测 lam=858 -> 2872 MB、lam=1001 -> 3966 MB。
# 因此真正的杠杆是把 rho 网格压在预测拐点附近，不让 lam 冲高。
LAM_CAP = float(os.environ.get("STAGE3_LAMCAP", str(490.0 * NPOD / 2.0)))

# ---- 预测拐点（阶段二 5 种子实测校准；按 pod 扩时与 nPod 无关）----
U_L, U_C = 0.68, 0.969
F_OBL, F_ADA = 0.822, 0.961
BETA_EFF = U_C / (U_L + U_C)  # 0.588

N_GRID = int(os.environ.get("STAGE3_NGRID", "10"))
MARGIN_LO = float(os.environ.get("STAGE3_MARGIN_LO", "0.10"))
MARGIN_HI = float(os.environ.get("STAGE3_MARGIN_HI", "0.04"))
RHO_LO_ENV = os.environ.get("STAGE3_RHO_LO")
RHO_HI_ENV = os.environ.get("STAGE3_RHO_HI")
DEADLINES = [0.1, 0.25, 0.5, 1.0, 2.0]


def lam_healthy(beta):
    return min(B_AGG / beta, L_AGG / (1.0 - beta)) / REQ_MBIT


def rho_h_pred(beta):
    return U_L * beta / (1.0 - beta) if beta < BETA_EFF else U_C


def rho_obl_pred(beta):
    return min(rho_h_pred(beta), F_OBL * U_C)


def rho_ada_pred(beta):
    return min(rho_h_pred(beta), F_ADA * U_C)


def grid_window(beta):
    """网格窗口 = [最低预测拐点 - MARGIN_LO, 最高预测拐点 + MARGIN_HI]。

    尺度不变性是待检验的假设，所以窗口按预测给，不按实测给；
    若真实拐点移出窗口，knee tag 会报 below-grid / above-grid，这本身就是证据。
    """
    if RHO_LO_ENV is not None and RHO_HI_ENV is not None:
        return float(RHO_LO_ENV), float(RHO_HI_ENV)
    knees = (rho_h_pred(beta), rho_obl_pred(beta), rho_ada_pred(beta))
    lo = max(0.30, min(knees) - MARGIN_LO)
    hi = min(1.10, max(knees) + MARGIN_HI)
    return lo, hi


def rho_grid(beta):
    lh = lam_healthy(beta)
    lo, hi = grid_window(beta)
    out = []
    for i in range(N_GRID):
        r = lo + (hi - lo) * i / (N_GRID - 1)
        if r * lh > LAM_CAP:
            r = LAM_CAP / lh
        if not out or r - out[-1] > 1e-6:
            out.append(r)
    return out


def run(policy, beta, failed, seed, rho):
    lam = round(rho * lam_healthy(beta), 1)
    cmd = [BIN,
           "--policy=%s" % policy,
           "--nPod=%d" % NPOD,
           "--srvPerPod=%d" % SRV_PER_POD,
           "--planes=%d" % PLANES,
           "--accessRate=%gMbps" % ACCESS,
           "--sndBufKB=%d" % BUF_KB,
           "--rcvBufKB=%d" % BUF_KB,
           "--beta=%s" % beta,
           "--failed=%d" % failed,
           "--degrade=%g" % DEGRADE,
           "--seed=%d" % seed,
           "--lam=%s" % lam,
           "--tEnd=%s" % T_END,
           "--tMeasure=%s" % T_MEASURE,
           "--deadline=%s" % DEADLINE_MAIN]
    if PARTLOG_DIR:
        tag = "npod%d_b%03d_s%d_%s_f%d_r%.4f" % (NPOD, round(beta * 100), seed,
                                                 policy[:3], failed, rho)
        cmd.append("--partLog=%s/%s.txt" % (PARTLOG_DIR, tag))
    t0 = time.time()
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    i = out.find("{")
    if i < 0:
        return None
    try:
        res = json.loads(out[i:])
    except json.JSONDecodeError:
        return None
    res["wallSec"] = round(time.time() - t0, 2)
    return res


def knee_from_grid(rows, dl_index):
    """线性插值求准时率穿过 THRESH 的 rho。"""
    pts = sorted((r["rho"], r["ontime"][dl_index]) for r in rows if r is not None)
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
            return r0 + t * (r1 - r0), "ok"
    return None, "no-cross"


def main():
    beta = float(sys.argv[1])
    seed = int(sys.argv[2])
    outpath = sys.argv[3]

    grid = rho_grid(beta)
    lh = lam_healthy(beta)
    lo, hi = grid_window(beta)
    t_rec = time.time()

    # ---- 1) 健康网格（STAGE3_SKIP_HEALTHY=1 时跳过）----
    healthy = []
    knee_h = {}
    if SKIP_HEALTHY:
        print("SKIP healthy nPod=%d beta=%.2f seed=%d  degrade=%g  grid=%d pts [%.3f,%.3f]"
              % (NPOD, beta, seed, DEGRADE, len(grid), lo, hi))
    else:
        for r in grid:
            res = run("oblivious", beta, 0, seed, r)
            if res is None:
                print("FAIL healthy beta=%.2f seed=%d rho=%.3f" % (beta, seed, r))
                return 1
            res["rho"] = round(r, 4)
            healthy.append(res)

        for i, dl in enumerate(DEADLINES):
            k, tag = knee_from_grid(healthy, i)
            knee_h[str(dl)] = {"rho": None if k is None else round(k, 4), "tag": tag}

    rec = {
        "scale": {"nPod": NPOD, "srvPerPod": SRV_PER_POD, "planes": PLANES,
                  "nSrv": NSRV, "bufKB": BUF_KB, "accessMbps": ACCESS,
                  "degrade": DEGRADE},
        "beta": beta, "seed": seed, "lamHealthy": round(lh, 2),
        "lamCap": LAM_CAP,
        "gridWindow": [round(lo, 4), round(hi, 4)],
        "grid": [round(r, 4) for r in grid],
        "healthy": ({"skipped": "STAGE3_SKIP_HEALTHY=1", "rows": healthy}
                    if SKIP_HEALTHY else {"knee": knee_h, "rows": healthy}),
        "degraded": {},
    }
    if not SKIP_HEALTHY:
        print("healthy nPod=%d access=%gMbps beta=%.2f seed=%d knee(0.5)=%s (%s)  "
              "grid=%d pts [%.3f,%.3f]  lam_h=%.1f cap=%.0f"
              % (NPOD, ACCESS, beta, seed, knee_h["0.5"]["rho"], knee_h["0.5"]["tag"],
                 len(grid), lo, hi, lh, LAM_CAP))

    # ---- 2) 降级：先探测 ----
    # STAGE3_HEALTHY_ONLY=1 时只跑健康态（用于 nPod=8 这类单次仿真 11 分钟、
    # 峰值内存 7.5 GB、无法并行的规模：只需 rho_h 来回答 u_C 的规模依赖）。
    if os.environ.get("STAGE3_HEALTHY_ONLY", "0") == "1":
        rec["degraded"] = {"skipped": "STAGE3_HEALTHY_ONLY=1"}
        rec["wallSec"] = round(time.time() - t_rec, 1)
        print("SKIP degraded  nPod=%d beta=%.2f seed=%d  (STAGE3_HEALTHY_ONLY=1)"
              % (NPOD, beta, seed))
        with open(outpath, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        return 0

    kh = (knee_h.get("0.5") or {}).get("rho")

    for pol in ("oblivious", "adaptive"):
        # STAGE3_SKIP_HEALTHY=1 时没有健康行可比对，直接跑降级全网格
        if not SKIP_HEALTHY:
            cand = [r for r in grid if kh is None or r <= kh + 1e-9]
            probe_rho = cand[-1] if cand else grid[0]
            probe = run(pol, beta, 1, seed, probe_rho)
            if probe is None:
                print("FAIL probe %s beta=%.2f seed=%d" % (pol, beta, seed))
                return 1
            probe["rho"] = round(probe_rho, 4)

            ref = None
            for r in healthy:
                if abs(r["rho"] - probe_rho) < 1e-9:
                    ref = r
                    break
            same = (ref is not None
                    and abs(ref["rctMean"] - probe["rctMean"]) < 1e-9
                    and abs(ref["rctP99"] - probe["rctP99"]) < 1e-9
                    and ref["reqs"] == probe["reqs"])

            if same and probe["ontimeFrac"] >= THRESH:
                rec["degraded"][pol] = {
                    "mode": "equal-to-healthy",
                    "probe": probe,
                    "knee": knee_h,
                }
                print("OK %-10s nPod=%d beta=%.2f seed=%d  degraded == healthy (bit-identical)"
                      % (pol, NPOD, beta, seed))
                continue

        rows = []
        for r in grid:
            res = run(pol, beta, 1, seed, r)
            if res is None:
                print("FAIL degraded %s beta=%.2f seed=%d rho=%.3f" % (pol, beta, seed, r))
                return 1
            res["rho"] = round(r, 4)
            rows.append(res)
        kd = {}
        for i, dl in enumerate(DEADLINES):
            k, tag = knee_from_grid(rows, i)
            kd[str(dl)] = {"rho": None if k is None else round(k, 4), "tag": tag}
        rec["degraded"][pol] = {"mode": "full-grid", "knee": kd, "rows": rows}
        print("OK %-10s nPod=%d beta=%.2f seed=%d  degraded knee(0.5)=%s (%s)"
              % (pol, NPOD, beta, seed, kd["0.5"]["rho"], kd["0.5"]["tag"]))

    rec["wallSec"] = round(time.time() - t_rec, 1)
    with open(outpath, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
