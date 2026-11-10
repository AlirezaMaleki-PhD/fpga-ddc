#!/usr/bin/env bash
# Synthesize the DDC with Yosys and print the resource summary.
# Usage (from anywhere):   bash syn/run_yosys.sh
set -e
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO/rtl/mem"
echo "Running Yosys (takes a few minutes)..."
yosys -q -l "$REPO/syn/yosys.log" -s "$REPO/syn/synth_xilinx.ys"
echo
echo "===== Resource summary (also saved in syn/yosys_utilization.txt) ====="
grep -E "Number of cells|LUT[1-6]|FD[RSCP]E|CARRY|DSP48|RAMB|RAM[0-9]|SRL|MUXF" \
     "$REPO/syn/yosys_utilization.txt" | tail -n 30