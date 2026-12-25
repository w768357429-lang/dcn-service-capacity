#!/bin/bash
# 逐平面打点：16 台、beta=0.60、健康态、3 种子、复用 [0.6965,1.009] 的 10 点网格。
# 只跑健康态（STAGE3_HEALTHY_ONLY=1），因为 §7 要验证的是"响应时间是 8 块平面时间的最大值"这条序统计论证。
set -u
ROOT="${DCN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$ROOT" || exit 1
OUTDIR="${DCN_OUT:-$ROOT/rerun}"
mkdir -p "$OUTDIR" "$ROOT/partlogs/npod4"
rm -f "$OUTDIR/stage3_parts_healthy.jsonl"
export STAGE3_NPOD=4
export STAGE3_HEALTHY_ONLY=1
export STAGE3_PARTLOG_DIR="${STAGE3_PARTLOG_DIR:-$ROOT/partlogs/npod4}"
export STAGE3_RHO_LO=0.6965
export STAGE3_RHO_HI=1.009
export STAGE3_NGRID=10
for s in 1 2 3; do
  echo "=== seed $s $(date) ==="
  python3 -u code/stage3_scale.py 0.60 "$s" "$OUTDIR/stage3_parts_healthy.jsonl"
done
echo "PARTS DONE $(date)"