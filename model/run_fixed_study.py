"""
Fixed-point word-length study.

For each word length in the design, sweep it while the others are held
either at "ideal" (huge) values or at the default design values, and
measure what it costs:

  * NCO table address bits -> SFDR (phase-truncation spurs)
  * NCO table word length  -> SFDR (amplitude-quantisation spurs)
  * datapath word length   -> SQNR (fixed vs floating-point output)
  * coefficient word length-> stopband attenuation of the quantised filters

Usage (from the repo root):
    python model/run_fixed_study.py
"""

import os
from dataclasses import replace

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import signal

from ddc_float import DDC, DDCConfig, cic_response
from ddc_fixed import DDCFixed, FixedConfig, quantize

DOCS = os.path.join(os.path.dirname(__file__), "..", "docs")
os.makedirs(DOCS, exist_ok=True)

N_OUT = 4096          # output samples analysed
DROP = 32             # output samples discarded (filter start-up)
K_TONE = 393          # tone placed exactly on FFT bin 393 (~150 kHz)
AMP = 0.45            # amplitude of each input tone (two tones -> 0.9 peak)


def db(x):
    return 10 * np.log10(np.maximum(x, 1e-30))


def make_input(ddc_fx, with_blocker):
    """Tone exactly on an output FFT bin (coherent sampling, no window
    needed) plus an optional blocker 2 MHz away."""
    c = ddc_fx.cfg
    dec = int(round(c.fs_in / c.fs_out))
    n_in = (N_OUT + DROP) * dec
    t = np.arange(n_in) / c.fs_in
    f0 = ddc_fx.f_nco_actual
    x = AMP * np.cos(2 * np.pi * (f0 + K_TONE * c.fs_out / N_OUT) * t)
    if with_blocker:
        x += AMP * np.cos(2 * np.pi * (f0 + 2.0e6) * t)
    return quantize(x, ddc_fx.fc.in_bits)


def sfdr(fc):
    """Spurious-free dynamic range of the fixed-point output [dBc]."""
    d = DDCFixed(fc=fc)
    y = d.process_float_units(make_input(d, with_blocker=False))[-N_OUT:]
    P = np.abs(np.fft.fft(y)) ** 2
    spurs = P.copy()
    spurs[K_TONE - 1:K_TONE + 2] = 0
    return db(P[K_TONE] / spurs.max())


def sqnr(fc):
    """Fixed-point output vs floating-point output for the same input [dB]."""
    d = DDCFixed(fc=fc)
    x_q = make_input(d, with_blocker=True)
    y_fx = d.process_float_units(x_q)[-N_OUT:]

    cfg_ref = replace(DDCConfig(), f_center=d.f_nco_actual)
    lut_gain = ((1 << (fc.lut_bits - 1)) - 1) / (1 << (fc.lut_bits - 1))
    x_ref = x_q / (1 << (fc.in_bits - 1))
    y_fl = DDC(cfg_ref).process(x_ref)[-N_OUT:] * lut_gain

    err = y_fx - y_fl
    return db(np.mean(np.abs(y_fl) ** 2) / np.mean(np.abs(err) ** 2))


def stopband_atten(fc):
    """Alias rejection of the chain using the *quantised* coefficients [dB]."""
    d = DDCFixed(fc=fc)
    c = d.cfg
    scale = 1 << (fc.coef_bits - 1)
    f = np.linspace(c.fs_out - c.f_pass, c.fs_cfir, 4000)
    H = (cic_response(f, c.fs_in, c.cic_R, c.cic_N, c.cic_M)
         * np.abs(signal.freqz(d.h_cfir_q / scale, worN=f, fs=c.fs_cic)[1])
         * np.abs(signal.freqz(d.h_hb_q / scale, worN=f, fs=c.fs_cfir)[1]))
    return -20 * np.log10(H.max())


# Settings so large that their quantisation error is negligible.
IDEAL = FixedConfig(lut_addr_bits=18, lut_bits=24, data_bits=24, coef_bits=24)

# Targets the design must meet
SPEC = {"SFDR": 80.0, "SQNR": 70.0, "Stopband": 64.0}


def main():
    base = FixedConfig()
    sweeps = [
        ("lut_addr_bits", range(8, 19, 2), sfdr, "NCO table address bits", "SFDR [dBc]"),
        ("lut_bits", range(10, 21, 2), sfdr, "NCO table word length [bits]", "SFDR [dBc]"),
        ("data_bits", range(12, 23, 2), sqnr, "Datapath word length [bits]", "SQNR vs float [dB]"),
        ("coef_bits", range(10, 23, 2), stopband_atten, "Coefficient word length [bits]",
         "Stopband attenuation [dB]"),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(10, 7))
    for ax, (name, values, metric, xlabel, ylabel) in zip(axes.flat, sweeps):
        values = list(values)
        chosen = getattr(base, name)
        print(f"\nSweeping {name}   (isolated = others ideal, default = others at default)")
        iso, dflt = [], []
        for v in values:
            iso.append(metric(replace(IDEAL, **{name: v})))
            dflt.append(metric(replace(base, **{name: v})))
            mark = "  <- chosen" if v == chosen else ""
            print(f"  {name:14s} = {v:2d}   isolated {iso[-1]:6.1f} dB   default {dflt[-1]:6.1f} dB{mark}")
        ax.plot(values, iso, "o-", label="others ideal")
        ax.plot(values, dflt, "s--", label="others at default")
        if chosen in values:
            ax.plot(chosen, dflt[values.index(chosen)], "o", ms=13, mfc="none",
                    mec="red", mew=2, label=f"chosen: {chosen}")
        ax.set(xlabel=xlabel, ylabel=ylabel)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)

    fig.suptitle("Fixed-point word-length study")
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "fixed_study.png"), dpi=150)

    results = {"SFDR": sfdr(base), "SQNR": sqnr(base), "Stopband": stopband_atten(base)}
    print("\nDefault configuration:", base)
    for k, v in results.items():
        ok = "PASS" if v >= SPEC[k] else "FAIL"
        print(f"  {k:9s}: {v:6.1f} dB   (spec >= {SPEC[k]:.0f} dB)  {ok}")
    print("Plot saved to docs/fixed_study.png")


if __name__ == "__main__":
    main()