#!/bin/bash
# 32 台补 β 点总批次（约 28 h 串行）
#   A) 新 β 0.52 / 0.54 / 0.56，种子 1-3，网格由 stage3_scale.py 按预测拐点自动给
#   B) β 0.50 / 0.55 补种子 4-6，网格与 lamCap 原样复用旧格（同格必须同网格）
set -u
ROOT="${DCN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$ROOT" || exit 1
OUTDIR="${DCN_OUT:-$ROOT/rerun}"
mkdir -p "$OUTDIR"
LOG="$OUTDIR/batch_all.log"
echo "BATCH_START $(date +%F' '%H:%M)" >> "$LOG"

for b in 0.52 0.54 0.56; do
  for s in 1 2 3; do
    STAGE3_NPOD=8 STAGE3_LAMCAP=1960.0 \
      python3 code/stage3_scale.py "$b" "$s" "$OUTDIR/stage3_npod8_beta${b}_extra.jsonl" >> "$LOG" 2>&1
    echo "STAGE_A beta=$b seed=$s rc=$? $(date +%F' '%H:%M)" >> "$LOG"
  done
done

for s in 4 5 6; do
  STAGE3_NPOD=8 STAGE3_RHO_LO=0.50 STAGE3_RHO_HI=0.769 STAGE3_NGRID=8 STAGE3_LAMCAP=1760.0 \
    python3 code/stage3_scale.py 0.50 "$s" "$OUTDIR/stage3_npod8_beta050_extra.jsonl" >> "$LOG" 2>&1
  echo "STAGE_B 0.50 seed=$s rc=$? $(date +%F' '%H:%M)" >> "$LOG"
  STAGE3_NPOD=8 STAGE3_RHO_LO=0.62 STAGE3_RHO_HI=0.889 STAGE3_NGRID=8 STAGE3_LAMCAP=1850.0 \
    python3 code/stage3_scale.py 0.55 "$s" "$OUTDIR/stage3_npod8_beta055_extra.jsonl" >> "$LOG" 2>&1
  echo "STAGE_B 0.55 seed=$s rc=$? $(date +%F' '%H:%M)" >> "$LOG"
done

echo "BATCH_DONE $(date +%F' '%H:%M)" >> "$LOG"