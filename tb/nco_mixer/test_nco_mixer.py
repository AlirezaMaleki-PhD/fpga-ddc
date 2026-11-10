"""
cocotb testbench for rtl/nco_mixer.v

Drives samples into the RTL, collects the outputs, and checks them
bit-for-bit against nco_mix() from the fixed-point model.
"""

import os
import random
import sys

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

# make model/ importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "model"))
from ddc_fixed import FixedConfig, nco_fcw, nco_mix, quantize  # noqa: E402

FC = FixedConfig()
IN_MASK = (1 << FC.in_bits) - 1
FLUSH_CYCLES = 20            # idle cycles at the end to empty the pipeline


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst.value = 1
    dut.in_valid.value = 0
    dut.in_data.value = 0
    dut.fcw.value = 0
    for _ in range(5):
        await FallingEdge(dut.clk)
    dut.rst.value = 0


async def run(dut, x_q, fcw, valid_prob=1.0, seed=0):
    """Feed x_q into the DUT (with random idle cycles if valid_prob < 1).
    Inputs are changed and outputs sampled on the falling edge, so there
    are no races with the rising edge where the RTL registers update."""
    rng = random.Random(seed)
    dut.fcw.value = fcw
    outputs = []
    idx, idle = 0, 0
    while idx < len(x_q) or idle < FLUSH_CYCLES:
        await FallingEdge(dut.clk)
        if int(dut.out_valid.value) == 1:
            outputs.append((dut.out_i.value.to_signed(), dut.out_q.value.to_signed()))
        if idx < len(x_q) and rng.random() < valid_prob:
            dut.in_valid.value = 1
            dut.in_data.value = int(x_q[idx]) & IN_MASK
            idx += 1
        else:
            dut.in_valid.value = 0
            if idx >= len(x_q):
                idle += 1
    return outputs


def check(dut, x_q, fcw, outputs):
    exp_i, exp_q = nco_mix(np.asarray(x_q, dtype=np.int64), fcw, FC)
    expected = list(zip(exp_i.tolist(), exp_q.tolist()))
    assert len(outputs) == len(expected), \
        f"got {len(outputs)} outputs, expected {len(expected)}"
    bad = [(k, outputs[k], expected[k]) for k in range(len(expected))
           if outputs[k] != expected[k]]
    assert not bad, f"{len(bad)} mismatches; first (index, rtl, model): {bad[:5]}"
    dut._log.info(f"{len(expected)} samples match the model bit-for-bit")


@cocotb.test()
async def tone_continuous(dut):
    """20.15 MHz tone, valid every cycle, NCO at 20 MHz."""
    await reset(dut)
    fs, n = 100e6, 3000
    t = np.arange(n) / fs
    x_q = quantize(0.9 * np.cos(2 * np.pi * 20.15e6 * t), FC.in_bits)
    fcw = nco_fcw(20e6, fs, FC.phase_bits)
    outputs = await run(dut, x_q, fcw)
    check(dut, x_q, fcw, outputs)


@cocotb.test()
async def random_with_gaps(dut):
    """Random full-scale samples (including the extreme values), random FCW,
    and random idle cycles: the phase must only advance on valid samples."""
    await reset(dut)
    rng = random.Random(1)
    lo, hi = -(1 << (FC.in_bits - 1)), (1 << (FC.in_bits - 1)) - 1
    x_q = [lo, hi, lo, hi] + [rng.randint(lo, hi) for _ in range(3000)]
    fcw = rng.getrandbits(FC.phase_bits)
    outputs = await run(dut, x_q, fcw, valid_prob=0.6, seed=2)
    check(dut, x_q, fcw, outputs)