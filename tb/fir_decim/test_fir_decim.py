"""
cocotb testbench for rtl/fir_decim.v

The same RTL module is used for both DDC filters. Choose which one to test:
    make                 (CIC compensation FIR, the default)
    make FILTER=hb       (half-band)

Checks the RTL bit-for-bit against fir_decimate_fixed() from the model.
"""

import os
import random
import sys

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "model"))
from ddc_fixed import DDCFixed, fir_decimate_fixed  # noqa: E402

FILTER = os.environ.get("FILTER", "cfir")
DDC = DDCFixed()
FC = DDC.fc
H = DDC.h_cfir_q if FILTER == "cfir" else DDC.h_hb_q
DEC = 2
D_BITS = FC.data_bits
LO, HI = -(1 << (D_BITS - 1)), (1 << (D_BITS - 1)) - 1
MASK = (1 << D_BITS) - 1
SPACING = 16      # clocks between input samples (CIC output rate in the DDC)


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst.value = 1
    dut.in_valid.value = 0
    dut.in_data.value = 0
    for _ in range(5):
        await FallingEdge(dut.clk)
    dut.rst.value = 0


async def run(dut, x, max_extra_gap=0, seed=0):
    """One input every SPACING clocks (plus a random extra gap)."""
    rng = random.Random(seed)
    outputs = []
    idx, wait, idle = 0, 0, 0
    while idx < len(x) or idle < 3 * len(H):
        await FallingEdge(dut.clk)
        if int(dut.out_valid.value) == 1:
            outputs.append(dut.out_data.value.to_signed())
        dut.in_valid.value = 0
        if idx < len(x):
            if wait == 0:
                dut.in_valid.value = 1
                dut.in_data.value = int(x[idx]) & MASK
                idx += 1
                wait = SPACING - 1 + rng.randint(0, max_extra_gap)
            else:
                wait -= 1
        else:
            idle += 1
    return outputs


def check(dut, x, outputs):
    expected = fir_decimate_fixed(np.asarray(x, dtype=np.int64), H, DEC,
                                  FC.coef_bits, D_BITS).tolist()
    assert int(dut.overrun.value) == 0, "overrun: inputs arrived too fast"
    assert len(outputs) == len(expected), \
        f"got {len(outputs)} outputs, expected {len(expected)}"
    bad = [(k, outputs[k], expected[k]) for k in range(len(expected))
           if outputs[k] != expected[k]]
    assert not bad, f"{len(bad)} mismatches; first (index, rtl, model): {bad[:5]}"
    dut._log.info(f"[{FILTER}] {len(expected)} outputs match the model bit-for-bit")


@cocotb.test()
async def impulse(dut):
    """An impulse must reproduce the coefficients (every 2nd one, decimated)."""
    await reset(dut)
    x = [0] * 10 + [HI] + [0] * 80
    check(dut, x, await run(dut, x))


@cocotb.test()
async def random_full_scale(dut):
    """Random data including the extreme values: tests rounding and saturation."""
    await reset(dut)
    rng = random.Random(7)
    x = [rng.choice([LO, HI]) if rng.random() < 0.1 else rng.randint(LO, HI)
         for _ in range(1000)]
    check(dut, x, await run(dut, x, max_extra_gap=5, seed=8))


@cocotb.test()
async def worst_case_pattern(dut):
    """Input whose signs match the coefficients: the largest possible output,
    which must saturate exactly like the model."""
    await reset(dut)
    pattern = [HI if c >= 0 else LO for c in H[::-1]]
    x = pattern * 20
    check(dut, x, await run(dut, x))