#!/bin/bash
set -u
ROOT="${DCN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$ROOT" || exit 1
OUTDIR="${DCN_OUT:-$ROOT/rerun}"
mkdir -p "$OUTDIR"
OUT="$OUTDIR/n08b06.log"
say() { echo "$(date +%F' '%H:%M) $*" >> "$OUT"; }
say "start 32-server beta=0.60 extra seeds 4,5,6 (10-pt grid [0.58,0.92])"
for seed in 4 5 6; do
  STAGE3_NPOD=8 STAGE3_RHO_LO=0.58 STAGE3_RHO_HI=0.92 STAGE3_NGRID=10 STAGE3_LAMCAP=1760.0 \
    python3 code/stage3_scale.py 0.6 "$seed" "$OUTDIR/stage3_npod8_b06_extra.jsonl" >> "$OUT" 2>&1
  say "seed=$seed rc=$?"
done
say "N08B06_DONE"