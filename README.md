# Reproducibility package

*Service-Level Capacity under Degraded Fabrics: A Dual-Resource Model and
the Effective Regime Boundary in Multi-Plane AI Clusters*

This archive contains the simulator source, the campaign driver, the raw
per-run records, the per-plane chunk logs, and the analysis/plotting scripts
used to produce every table and figure in the paper.

## Layout

```
code/dcn-degraded.cc          ns-3 scratch source of the experiment
code/stage3_scale.py          campaign driver (configuration via environment)
code/run_parts_healthy.sh     batch for the per-plane chunk-time logs
code/run_beta_batch.sh        batch wrapper for beta-point runs (32 servers)
code/run_npod8_b06_extra.sh   batch wrapper for extra seeds at beta = 0.60
code/single_transfer_baselines.sh  single-transfer physical-consistency baselines (Table 3)
code/ext_driver.py            generic grid driver used for the two-plane check
code/spec_k2_npod4.json       run specification for the two-plane check (k = 2)

code/report_numbers_n6.py     main tables and in-text numbers (Tables 4-6, 9-11)
code/verify_preds_n6.py       predicted columns of Tables 4 and 5
code/holdout_calib.py         8-server calibration -> 16/32-server holdout (Sec. 5.2)
code/model_ablation.py        component ablation on held-out cells (Table 7)
code/robustness_holdout.py    planner-regime errors and seed bootstrap (Table 8)
code/baseline_logistic.py     4-parameter logistic control (Sec. 5.2)
code/equiv_tost_paired.py     paired TOST checks across sizes (Sec. 5.2)
code/trend_scale.py           scale-trend regression (Sec. 5.2)
code/plane_efficiency_n6.py   class efficiencies u_L and u_C; plane table and depth figure
code/plane_efficiency.py      same calculation as plane_efficiency_n6.py (compatibility)
code/knee_robust.py           knee robustness across batches
code/tails_final.py           tail-latency numbers (Sec. 5.6)
code/two_plane_check.py       two-plane (k = 2) knees and retentions (Sec. 5.4)
code/round6_sensitivity.py    allocator-rounding and d-estimate sensitivity (Sec. 5.5, Table 11)

code/plot_figs.py             regenerates Figures 2-4 and 6 (vector PDF + PNG)
code/plane_orderstat.py       regenerates knee(k) (knee_k.json) from partlogs
code/plot_planecount.py       regenerates Figure 5 from data/knee_k.json

data/*.jsonl                  raw per-run records, one JSON object per line
data/single_transfer_baselines.jsonl  raw RESULT records for Table 3
data/single_transfer_baselines_ms.csv  Table 3 values in milliseconds
data/knee_k.json              knee(k) detail: k = 1..8, every subset, every seed
data/model_ablation.json      Table 7 cell errors and constants
data/robustness_holdout.json  Table 8 regime errors and bootstrap intervals
data/round6_sensitivity.json  round-6 rounding/estimation summary (Table 11)
data/round6/*.json            per-seed corrected-allocator and biased-estimate knees
partlogs/*.txt                per-plane chunk logs (16 servers, beta = 0.60)
```

The data directory contains the full 32-server campaign: the beta-point
batches `stage3_npod8_beta050_extra`, `beta052_extra`, `beta052_fix`,
`beta054_extra`, `beta054_low`, `beta055_extra`, `beta056_extra`,
`beta056_low`, and the extra seeds `stage3_npod8_b06_extra`, in addition to
the base records and the transition-table files
`stage3_trim_npod2_b052/b054/b056.jsonl` and
`stage3_trim_npod4_b052/b054/b056.jsonl`.

## Citation

If you use this package, please cite the accompanying article. `CITATION.cff`
carries the author and licence metadata for reference managers.

## Environment

The analysis and plotting scripts need only Python 3 with numpy, scipy and
matplotlib; the plotting scripts additionally require a LaTeX installation
providing `pdflatex` on `PATH` (Matplotlib PGF backend with `text.usetex`).
They do not invoke ns-3. They locate the records through `../data` relative
to `code/` (override with the `REPRO_DATA` environment variable if the data
are moved).

The simulator campaign used Ubuntu 20.04, 8 vCPU, 10 GB RAM and ns-3.37
(`~/ns-allinone-3.37/ns-3.37`). Build the simulator:

```
cp code/dcn-degraded.cc <ns-3.37>/scratch/
./ns3 build dcn-degraded
```

Set `DCN_BIN` to the built binary for any campaign rerun; the default is
`~/ns-allinone-3.37/ns-3.37/build/scratch/ns3.37-dcn-degraded-optimized`:

```
export DCN_BIN=/path/to/ns-3.37/build/scratch/ns3.37-dcn-degraded-optimized
```

Only `stage3_scale.py` and `ext_driver.py` invoke the simulator; all scripts
under "Regenerating the paper" read the packaged records and run without
ns-3. The batch wrappers in `code/` call `stage3_scale.py` and write new
outputs into `rerun/` unless `DCN_OUT` is set.

## Regenerating the paper

Run from anywhere inside the unpacked archive:

```
python code/report_numbers_n6.py     # tables and in-text numbers
python code/verify_preds_n6.py       # predicted columns of Tables 4-5
python code/holdout_calib.py         # 8-server calibration -> 16/32-server holdout
python code/model_ablation.py        # component ablation -> data/model_ablation.json
python code/robustness_holdout.py    # planner regimes + bootstrap -> data/robustness_holdout.json
python code/baseline_logistic.py     # logistic control
python code/equiv_tost_paired.py     # paired TOST descriptive checks
python code/trend_scale.py           # scale-trend regression
python code/plane_efficiency_n6.py   # plane table and u_C per size, depth figure data
python code/knee_robust.py           # knee robustness
python code/tails_final.py           # tail-latency numbers
python code/two_plane_check.py       # two-plane (k = 2) check in Sec. 5.4
python code/round6_sensitivity.py    # rounding/estimation sensitivity -> data/round6_sensitivity.json
python code/plot_figs.py             # Figures 2-4 and 6 into figs/
python code/plane_orderstat.py       # knee(k) -> data/knee_k.json (needs partlogs/)
python code/plot_planecount.py       # Figure 5 into figs/
```

Figures are emitted as vector PDF with Computer Modern text and math via the
Matplotlib PGF backend (`pdflatex` + `text.usetex`), matching the fonts of the
manuscript template; font sizes are 7--8.5 pt as in the submitted figures.

## Rerunning a campaign

`stage3_scale.py` is driven entirely by environment variables:

| variable | meaning |
|---|---|
| `STAGE3_NPOD` | pods (2 → 8 servers, 4 → 16, 8 → 32) |
| `STAGE3_DEGRADE` | residual capacity ratio of one plane (`0` = healthy) |
| `STAGE3_RHO_LO` / `STAGE3_RHO_HI` / `STAGE3_NGRID` | load grid |
| `STAGE3_HEALTHY_ONLY` | `1` = healthy pass only |
| `STAGE3_SKIP_HEALTHY` | `1` = degradation pass only |
| `STAGE3_LAMCAP` | normalising capacity |
| `STAGE3_PARTLOG_DIR` | directory for per-plane chunk logs (wrapper default: `partlogs/npod4`) |
| `DCN_BIN` | path to the built simulator binary |
| `DCN_OUT` | output directory for new campaign runs (default: `rerun/`) |

Example (the per-plane logging batch, 16 servers, beta = 0.60):

```
export DCN_BIN=/path/to/ns-3.37/build/scratch/ns3.37-dcn-degraded-optimized
sh code/run_parts_healthy.sh
```

All paths are derived from the script location: `DCN_ROOT` (default: parent
of `code/`) is the campaign root and `DCN_OUT` (default: `DCN_ROOT/rerun`)
receives new outputs, so the wrappers run from an unpacked archive without
editing host paths. Set `NS3_DIR` for `single_transfer_baselines.sh` if ns-3
is not under `~/ns-allinone-3.37/ns-3.37`.

## Single-transfer physical-consistency baselines (Table 3)

The four rows of Table 3 come from four single-transfer runs of
`scratch/dcn-degraded` driven by `code/single_transfer_baselines.sh` (the
original `diag.sh`). After building the simulator as above, run the script
from any directory on a host that has ns-3.37 at
`~/ns-allinone-3.37/ns-3.37` (or edit the `cd` line on the first line):

```
bash code/single_transfer_baselines.sh
```

Each call fixes `--failed=0 --lam=2 --tEnd=1.0 --tMeasure=0.3` and varies the
path or link rates. The raw output lines are preserved verbatim in
`data/single_transfer_baselines.jsonl` (one JSON object per run, `seed=1`).
The paper reports `rctMean` in seconds multiplied by 1000 and rounded to
0.1 ms; `data/single_transfer_baselines_ms.csv` lists the same four records
in milliseconds next to the theoretical 2 MB completion time obtained by
dividing 2 MB by the path rate.

## Two-plane degradation check (Section 5.4)

`data/stage3_k2_npod4.jsonl` holds the six records for sixteen servers,
`beta = 0.60`, `d = 0.80`, two degraded planes (`failed = 2`), seeds 1-3 for
oblivious and adaptive routing (generic driver format: `tag`, `scale`, `beta`,
`seed`, `policy`, `grid`, `rows`, `knee`). `code/two_plane_check.py` reads them together
with the matching `k = 1` records in `data/stage3_npod4.jsonl` and prints the
knees and seed-paired retentions reported in Section 5.4 (sample standard
deviations). To rerun the campaign, build the simulator as above, set
`DCN_BIN`, edit the output path in `code/spec_k2_npod4.json` if needed, and
run:

```
python3 code/ext_driver.py code/spec_k2_npod4.json
```

New records are written to the path in `"out"` (relative to the current
working directory).

## Record format

Each JSONL line is one cell: `scale`, `beta`, `seed`, `lamHealthy`, `lamCap`,
the load `grid`, a `healthy` block and a `rows` list. `healthy.knee` and
`rows[*].ontime` are arrays over the `deadlines` list; `knee["0.5"]` is the
quantity used in the paper (deadline 0.5 s, on-time threshold 0.95).

Reading rules used throughout (Section 4.3):

1. a knee is taken only when `tag == "ok"`; `below-grid` and `above-grid`
   are discarded, never extrapolated;
2. a degradation record borrows its healthy reference by
   `(nPod, beta, seed)` when the batch skipped the healthy pass --- the healthy
   knee does not depend on `degrade`;
3. retention is paired seed by seed (`oblivious / healthy`, `adaptive / healthy`);
4. the `degrade = 0.6` row was re-run over a wider grid (`[0.44, 0.95]`,
   `stage3_d06redo.jsonl`), and the superseded rows in
   `stage3_degrade_npod4.jsonl` are skipped by every script (`SUPERSEDED`).

## Allocator rounding and estimation-error sensitivity (Section 5.5)

The adaptive arm allocates integer chunks by the largest-remainder rule in
`code/dcn-degraded.cc` (`--estDelta` adds a bias to the residual ratio used
only for the adaptive weights). `data/round6/round_s{1,2,3}.json` hold the
corrected allocator at `estDelta = 0`, and `est_m05` / `est_p05` hold the
±0.05 biased estimates for the same three seeds; all are ns-3 result records
with the same `knee` schema. Run:

```
python3 code/round6_sensitivity.py
```

It reads `data/stage3_npod4.jsonl` for the legacy rows and the nine
`data/round6/*.json` files, prints the per-seed and aggregated retentions,
gaps and paired changes, and rewrites `data/round6_sensitivity.json`.

The 16-server depth sweep now uses n = 5 at `d = 0.9` (eight-point grid
`[0.55, 0.92]`) and `d = 0.6` (fifteen-point grid `[0.44, 0.95]`), and the
eight-server `beta = 0.60` healthy sweep includes the extended seed-3 knee at
`rho = 1.0096`; `data/stage3_npod2.jsonl` and `data/stage3_degrade_npod4.jsonl`
carry the combined records.