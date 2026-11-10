"""
cocotb testbench for the complete DDC (rtl/ddc_top.v)

Checks the whole chain bit-for-bit against DDCFixed.process() and saves
the spectrum of the RTL output to docs/rtl_output_spectrum.png.
"""

import os
import random
import sys

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
sys.path.insert(0, os.path.join(REPO, "model"))
from ddc_fixed import DDCFixed, quantize  # noqa: E402

DDC = DDCFixed()
FC, CFG = DDC.fc, DDC.cfg
IN_MASK = (1 << FC.in_bits) - 1
DEC = 64                         # total decimation 16 * 2 * 2


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    dut.rst.value = 1
    dut.in_valid.value = 0
    dut.in_data.value = 0
    dut.fcw.value = DDC.fcw
    for _ in range(5):
        await FallingEdge(dut.clk)
    dut.rst.value = 0


async def run(dut, x_q, valid_prob=1.0, seed=0):
    """Feed x_q plus 4*DEC zeros (flushes the pipeline), collect outputs."""
    rng = random.Random(seed)
    stim = list(x_q) + [0] * (4 * DEC)
    outputs = []
    idx, idle = 0, 0
    while idx < len(stim) or idle < 200:
        await FallingEdge(dut.clk)
        if int(dut.out_valid.value) == 1:
            outputs.append((dut.out_i.value.to_signed(), dut.out_q.value.to_signed()))
        if idx < len(stim) and rng.random() < valid_prob:
            dut.in_valid.value = 1
            dut.in_data.value = int(stim[idx]) & IN_MASK
            idx += 1
        else:
            dut.in_valid.value = 0
            if idx >= len(stim):
                idle += 1
    return outputs


def check(dut, x_q, outputs):
    exp_i, exp_q = DDC.process(np.asarray(x_q, dtype=np.int64))
    expected = list(zip(exp_i.tolist(), exp_q.tolist()))
    assert int(dut.overrun.value) == 0, "a FIR overran"
    assert len(outputs) >= len(expected), \
        f"got {len(outputs)} outputs, expected at least {len(expected)}"
    got = outputs[:len(expected)]
    bad = [(k, got[k], expected[k]) for k in range(len(expected)) if got[k] != expected[k]]
    assert not bad, f"{len(bad)} mismatches; first (index, rtl, model): {bad[:5]}"
    dut._log.info(f"{len(expected)} complex outputs match the model bit-for-bit")
    return got


@cocotb.test()
async def tone_and_blocker(dut):
    """+150 kHz tone (wanted) and +2 MHz blocker (must be removed).
    Takes about a minute: 68,000 input samples."""
    await reset(dut)
    n_fft, k_tone, drop = 1024, 98, 40
    t = np.arange((n_fft + drop) * DEC) / CFG.fs_in
    f0 = DDC.f_nco_actual
    x = (0.45 * np.cos(2 * np.pi * (f0 + k_tone * CFG.fs_out / n_fft) * t)
         + 0.45 * np.cos(2 * np.pi * (f0 + 2.0e6) * t))
    x_q = quantize(x, FC.in_bits)

    got = check(dut, x_q, await run(dut, x_q))

    # ---- spectrum of the RTL output ----
    y = np.array([complex(i, q) for i, q in got[-n_fft:]]) / (1 << (FC.data_bits - 1))
    P = np.abs(np.fft.fft(y)) ** 2
    spurs = P.copy()
    spurs[k_tone - 1:k_tone + 2] = 0
    sfdr = 10 * np.log10(P[k_tone] / spurs.max())
    dut._log.info(f"RTL output: tone at {k_tone * CFG.fs_out / n_fft / 1e3:.1f} kHz, "
                  f"SFDR = {sfdr:.1f} dBc")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    f = np.fft.fftshift(np.fft.fftfreq(n_fft, 1 / CFG.fs_out))
    Pdb = 10 * np.log10(np.maximum(np.fft.fftshift(P) / n_fft**2, 1e-20))
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(f / 1e3, Pdb)
    ax.set(xlabel="Frequency [kHz]", ylabel="Magnitude [dBFS]", ylim=(-160, 0),
           title=f"RTL simulation output (Icarus): SFDR {sfdr:.1f} dBc, 2 MHz blocker removed")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(REPO, "docs", "rtl_output_spectrum.png"), dpi=150)
    assert sfdr > 80, f"SFDR {sfdr:.1f} dBc is below the 80 dBc spec"


@cocotb.test()
async def random_with_gaps(dut):
    """Random full-scale input with random idle cycles through the whole chain."""
    await reset(dut)
    rng = random.Random(11)
    lo, hi = -(1 << (FC.in_bits - 1)), (1 << (FC.in_bits - 1)) - 1
    x_q = [rng.randint(lo, hi) for _ in range(DEC * 120)]
    check(dut, x_q, await run(dut, x_q, valid_prob=0.7, seed=12))