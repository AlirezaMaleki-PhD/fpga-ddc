"""
cocotb testbench for rtl/cic_decim.v

Checks the RTL bit-for-bit against cic_fixed() from the fixed-point model.
"""

import os
import random
import sys

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "model"))
from ddc_float import DDCConfig  # noqa: E402
from ddc_fixed import FixedConfig, cic_fixed  # noqa: E402

CFG = DDCConfig()
FC = FixedConfig()
R, N, M = CFG.cic_R, CFG.cic_N, CFG.cic_M
D = FC.data_bits
LO, HI = -(1 << (D - 1)), (1 << (D - 1)) - 1
MASK = (1 << D) - 1


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst.value = 1
    dut.in_valid.value = 0
    dut.in_data.value = 0
    for _ in range(5):
        await FallingEdge(dut.clk)
    dut.rst.value = 0


async def run(dut, x, valid_prob=1.0, seed=0):
    """Feed x (plus R zeros so the last outputs come out), collect outputs."""
    rng = random.Random(seed)
    stim = list(x) + [0] * R
    outputs = []
    idx, idle = 0, 0
    while idx < len(stim) or idle < 20:
        await FallingEdge(dut.clk)
        if int(dut.out_valid.value) == 1:
            outputs.append(dut.out_data.value.to_signed())
        if idx < len(stim) and rng.random() < valid_prob:
            dut.in_valid.value = 1
            dut.in_data.value = int(stim[idx]) & MASK
            idx += 1
        else:
            dut.in_valid.value = 0
            if idx >= len(stim):
                idle += 1
    return outputs


def check(dut, x, outputs):
    expected = cic_fixed(np.asarray(x, dtype=np.int64), R, N, M, D).tolist()
    assert len(outputs) >= len(expected), \
        f"got {len(outputs)} outputs, expected at least {len(expected)}"
    got = outputs[:len(expected)]
    bad = [(k, got[k], expected[k]) for k in range(len(expected)) if got[k] != expected[k]]
    assert not bad, f"{len(bad)} mismatches; first (index, rtl, model): {bad[:5]}"
    dut._log.info(f"{len(expected)} outputs match the model bit-for-bit")


@cocotb.test()
async def full_scale_dc(dut):
    """Constant -max then +max input: output must settle exactly to the input
    value (tests the bit growth: no overflow, no saturation)."""
    await reset(dut)
    x = [LO] * 800 + [HI] * 800
    outputs = await run(dut, x)
    check(dut, x, outputs)
    assert outputs[45] == LO and outputs[95] == HI


@cocotb.test()
async def random_full_scale_with_gaps(dut):
    """Random full-scale data: the integrators wrap around many times,
    which must not affect the result. Random idle cycles on the input."""
    await reset(dut)
    rng = random.Random(5)
    x = [rng.randint(LO, HI) for _ in range(8000)]
    outputs = await run(dut, x, valid_prob=0.7, seed=6)
    check(dut, x, outputs)


@cocotb.test()
async def tone(dut):
    """Low-frequency tone (passes through) plus a tone near 6.25 MHz
    (rejected by the CIC nulls)."""
    await reset(dut)
    n = np.arange(8000)
    x = np.round(16000 * np.cos(2 * np.pi * 0.002 * n)
                 + 8000 * np.cos(2 * np.pi * 0.0627 * n)).astype(int)
    outputs = await run(dut, x)
    check(dut, x, outputs)