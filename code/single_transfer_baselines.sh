#!/bin/bash
NS3_DIR="${NS3_DIR:-$HOME/ns-allinone-3.37/ns-3.37}"
cd "$NS3_DIR" || exit 1
run() { echo "== $*"; ./ns3 run "scratch/dcn-degraded $* --failed=0 --lam=2 --tEnd=1.0 --tMeasure=0.3" 2>/dev/null | grep -E "RESULT"; }
# 跨 pod：8 平面应并行 -> 2MB / (8*100Mbps) = 21 ms
run --beta=1.0
# 跨 pod：8 平面 1Gbps -> 2MB / 8Gbps = 2.1 ms
run --beta=1.0 --accessRate=1Gbps --uplinkRate=10Gbps
# pod 内：600Mbps -> 2MB / 600Mbps = 28 ms
run --beta=0.0
# pod 内：6Gbps，且把接入链路压到 1Mbps，若仍快则确实走本地链路
run --beta=0.0 --localRate=6Gbps --accessRate=1Mbps