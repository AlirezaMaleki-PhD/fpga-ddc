"""
Floating-point reference model of the digital down-converter (DDC).

Signal chain (all rates for the default configuration):

    x[n] real, 100 MSPS
      -> NCO + complex mixer      (shift f_center to 0 Hz)
      -> CIC decimator, R=16      (100 MSPS -> 6.25 MSPS)
      -> CFIR, decimate by 2      (6.25 MSPS -> 3.125 MSPS, corrects CIC droop)
      -> Half-band, decimate by 2 (3.125 MSPS -> 1.5625 MSPS)
    y[m] complex (I/Q), 1.5625 MSPS

This model is the "golden reference". The fixed-point model and the RTL
are both checked against it.
"""

from dataclasses import dataclass, field

import numpy as np
from scipy import signal


# ---------------------------------------------------------------------------
# Specification
# ---------------------------------------------------------------------------
@dataclass
class DDCConfig:
    fs_in: float = 100e6        # input sample rate [Hz]
    f_center: float = 20e6      # NCO frequency: this input frequency moves to 0 Hz
    cic_R: int = 16             # CIC decimation factor
    cic_N: int = 5              # CIC number of stages
    cic_M: int = 1              # CIC differential delay
    f_pass: float = 600e3       # one-sided passband edge at the output [Hz]
    cfir_taps: int = 31         # CIC compensation FIR length
    hb_taps: int = 31           # half-band length (must be 4k+3)

    # derived rates
    fs_cic: float = field(init=False)
    fs_cfir: float = field(init=False)
    fs_out: float = field(init=False)

    def __post_init__(self):
        self.fs_cic = self.fs_in / self.cic_R
        self.fs_cfir = self.fs_cic / 2
        self.fs_out = self.fs_cfir / 2


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------
def nco(n_samples, f, fs, phase0=0.0):
    """Complex local oscillator exp(-j*2*pi*f*n/fs)."""
    n = np.arange(n_samples)
    return np.exp(-1j * (2 * np.pi * f / fs * n + phase0))


def cic_impulse_response(R, N, M=1):
    """A CIC filter is mathematically a moving average of length R*M,
    applied N times. Returns that FIR, normalised to unity DC gain."""
    box = np.ones(R * M)
    h = np.array([1.0])
    for _ in range(N):
        h = np.convolve(h, box)
    return h / (R * M) ** N


def cic_decimate(x, R, N, M=1):
    """CIC decimator (floating-point reference).

    In hardware the CIC is built from N integrators + N combs, which only
    works with wrap-around integer arithmetic. In floating point the
    integrators grow without bound and lose precision, so the reference
    model uses the equivalent FIR form instead (identical response)."""
    h = cic_impulse_response(R, N, M)
    y = signal.lfilter(h, 1.0, np.asarray(x, dtype=complex))
    return y[R - 1::R]          # same sample timing as the hardware CIC


def cic_response(f, fs_in, R, N, M=1):
    """Magnitude response of the CIC at frequency f (Hz, at the input rate)."""
    f = np.asarray(f, dtype=float)
    num = np.sin(np.pi * f * R * M / fs_in)
    den = R * M * np.sin(np.pi * f / fs_in)
    with np.errstate(invalid="ignore", divide="ignore"):
        h = np.where(np.abs(den) < 1e-12, 1.0, num / den)
    return np.abs(h) ** N


def fir_decimate(x, h, D):
    """Filter with FIR h and keep every D-th output sample."""
    return signal.lfilter(h, 1.0, x)[::D]


# ---------------------------------------------------------------------------
# Filter design
# ---------------------------------------------------------------------------
def design_cfir(cfg: DDCConfig):
    """CIC compensation FIR (runs at fs_cic, decimates by 2).

    Passband: gain = 1 / CIC droop, so CIC * CFIR is flat.
    Stopband: everything that would fold, after the decimate-by-2, into
    a region the half-band can no longer remove, i.e. onto [0, f_stop_hb].
    """
    fs = cfg.fs_cic
    f_stop_hb = cfg.fs_cfir / 2 - cfg.f_pass     # half-band stopband edge
    f_stop = cfg.fs_cfir - f_stop_hb             # = fs_cfir/2 + f_pass
    # Dense frequency grid for a least-squares design with a shaped passband
    pb = np.linspace(0, cfg.f_pass, 50)
    droop = cic_response(pb, cfg.fs_in, cfg.cic_R, cfg.cic_N, cfg.cic_M)
    bands = []
    desired = []
    for f1, f2, d1, d2 in zip(pb[:-1], pb[1:], 1 / droop[:-1], 1 / droop[1:]):
        bands += [f1, f2]
        desired += [d1, d2]
    bands += [f_stop, fs / 2]
    desired += [0, 0]
    weights = [1] * (len(pb) - 1) + [100]
    h = signal.firls(cfg.cfir_taps, bands, desired, weight=weights, fs=fs)
    return h


def design_halfband(cfg: DDCConfig):
    """Half-band FIR (runs at fs_cfir, decimates by 2).
    Every other coefficient is zero except the centre one."""
    fs = cfg.fs_cfir
    f_stop = fs / 2 - cfg.f_pass          # half-band symmetry around fs/4
    h = signal.remez(cfg.hb_taps, [0, cfg.f_pass, f_stop, fs / 2], [1, 0], fs=fs)
    # Force the exact half-band structure: taps at even distance from the
    # centre are exactly 0 (except the centre tap, which is exactly 0.5)
    c = cfg.hb_taps // 2
    for k in range(cfg.hb_taps):
        if (k - c) % 2 == 0 and k != c:
            h[k] = 0.0
    h[c] = 0.5
    return h


# ---------------------------------------------------------------------------
# Full DDC
# ---------------------------------------------------------------------------
class DDC:
    def __init__(self, cfg: DDCConfig = None):
        self.cfg = cfg or DDCConfig()
        self.h_cfir = design_cfir(self.cfg)
        self.h_hb = design_halfband(self.cfg)

    def process(self, x):
        c = self.cfg
        lo = nco(len(x), c.f_center, c.fs_in)
        bb = x * lo                                   # mix to baseband
        y = cic_decimate(bb, c.cic_R, c.cic_N, c.cic_M)
        y = fir_decimate(y, self.h_cfir, 2)
        y = fir_decimate(y, self.h_hb, 2)
        return y

    def overall_response(self, f_baseband):
        """Magnitude response of the whole chain vs baseband frequency
        (Hz, relative to f_center), before decimation aliasing."""
        c = self.cfg
        f = np.asarray(f_baseband, dtype=float)
        H_cic = cic_response(f, c.fs_in, c.cic_R, c.cic_N, c.cic_M)
        _, H_cfir = signal.freqz(self.h_cfir, worN=f, fs=c.fs_cic)
        _, H_hb = signal.freqz(self.h_hb, worN=f, fs=c.fs_cfir)
        return H_cic * np.abs(H_cfir) * np.abs(H_hb)