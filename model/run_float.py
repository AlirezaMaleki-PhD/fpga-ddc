"""
Run the floating-point DDC on a test signal and make the README plots.

Usage (from the repo root):
    python model/run_float.py
"""

import os

import matplotlib
matplotlib.use("Agg")                      # write PNG files, no window needed
import matplotlib.pyplot as plt
import numpy as np

from ddc_float import DDC, DDCConfig

DOCS = os.path.join(os.path.dirname(__file__), "..", "docs")
os.makedirs(DOCS, exist_ok=True)


def db(x):
    return 20 * np.log10(np.maximum(np.abs(x), 1e-12))


def main():
    cfg = DDCConfig()
    ddc = DDC(cfg)

    print("DDC configuration")
    print(f"  input rate     : {cfg.fs_in/1e6:8.4f} MSPS")
    print(f"  NCO frequency  : {cfg.f_center/1e6:8.4f} MHz")
    print(f"  after CIC      : {cfg.fs_cic/1e6:8.4f} MSPS  (R={cfg.cic_R}, N={cfg.cic_N})")
    print(f"  after CFIR     : {cfg.fs_cfir/1e6:8.4f} MSPS  ({cfg.cfir_taps} taps)")
    print(f"  output rate    : {cfg.fs_out/1e6:8.4f} MSPS  (half-band, {cfg.hb_taps} taps)")
    print(f"  passband       : +/-{cfg.f_pass/1e3:.0f} kHz")

    # ---------------- 1. Overall frequency response ----------------
    f = np.linspace(1, cfg.fs_cfir, 20000)           # 0 .. 3.125 MHz
    H = ddc.overall_response(f)
    pb = f <= cfg.f_pass
    ripple = db(H[pb]).max() - db(H[pb]).min()
    f_alias = cfg.fs_out - cfg.f_pass                # first frequency that aliases into the passband
    sb = f >= f_alias
    atten = -db(H[sb]).max()
    print(f"\nPassband ripple      : {ripple:.3f} dB (peak-to-peak)")
    print(f"Stopband attenuation : {atten:.1f} dB (above {f_alias/1e3:.0f} kHz)")

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(f / 1e6, db(H))
    ax.axvline(cfg.f_pass / 1e6, ls="--", c="gray", lw=0.8)
    ax.axvline(f_alias / 1e6, ls="--", c="gray", lw=0.8)
    ax.set(xlabel="Frequency offset from NCO [MHz]", ylabel="Magnitude [dB]",
           title="DDC overall response (CIC x CFIR x half-band)", ylim=(-140, 5))
    ax.grid(alpha=0.3)
    inset = ax.inset_axes([0.55, 0.55, 0.4, 0.35])
    inset.plot(f[pb] / 1e3, db(H[pb]))
    inset.set_title("passband [kHz]", fontsize=8)
    inset.tick_params(labelsize=7)
    inset.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "float_response.png"), dpi=150)

    # ---------------- 2. Test signal through the DDC ----------------
    n = 2**18
    t = np.arange(n) / cfg.fs_in
    f_tone = cfg.f_center + 150e3        # wanted tone: lands at +150 kHz
    f_blk = cfg.f_center + 2.0e6         # blocker: 2 MHz away, must be removed
    x = (0.5 * np.cos(2 * np.pi * f_tone * t)
         + 0.5 * np.cos(2 * np.pi * f_blk * t))
    y = ddc.process(x)
    y = y[64:]                           # drop filter start-up transient

    win = np.blackman(len(y))
    Y = np.fft.fftshift(np.fft.fft(y * win)) / np.sum(win)
    fy = np.fft.fftshift(np.fft.fftfreq(len(y), 1 / cfg.fs_out))

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(fy / 1e3, db(Y))
    ax.set(xlabel="Frequency [kHz]", ylabel="Magnitude [dBFS]",
           title="DDC output: tone at +150 kHz, 2 MHz blocker removed",
           ylim=(-160, 0))
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(DOCS, "float_output_spectrum.png"), dpi=150)

    peak = fy[np.argmax(np.abs(Y))]
    print(f"\nOutput tone found at  : {peak/1e3:.1f} kHz (expected ~150 kHz)")
    print(f"Plots saved to docs/float_response.png and docs/float_output_spectrum.png")


if __name__ == "__main__":
    main()