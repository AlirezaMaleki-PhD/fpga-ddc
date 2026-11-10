"""
Bit-accurate fixed-point model of the DDC.

Every operation here is exactly what the Verilog will do: integer
multiplies, arithmetic right shifts with rounding, wrap-around CIC
registers and saturation. The RTL testbenches will compare against
this model bit-for-bit.

Number formats (default configuration):
    input x          : in_bits  = 12-bit signed   (ADC samples)
    NCO phase        : 32-bit unsigned accumulator
    NCO LUT          : 2**lut_addr_bits entries of lut_bits-bit signed cos / -sin
    mixer, CIC, FIRs : data_bits = 16-bit signed outputs
    CIC registers    : data_bits + N*log2(R*M) bits, wrap-around
    FIR coefficients : coef_bits = 18-bit signed, scaled by 2**(coef_bits-1)
"""

from dataclasses import dataclass

import numpy as np

from ddc_float import DDCConfig, design_cfir, design_halfband


# ---------------------------------------------------------------------------
# Fixed-point helpers (all work on numpy int64 arrays)
# ---------------------------------------------------------------------------
def wrap(v, bits):
    """Two's-complement wrap-around to `bits` bits (what a register does)."""
    m = 1 << bits
    h = 1 << (bits - 1)
    return ((v + h) & (m - 1)) - h


def saturate(v, bits):
    """Clamp to the range of a `bits`-bit signed number."""
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    return np.clip(v, lo, hi)


def round_shift(v, s):
    """Arithmetic right shift by s with round-half-up: floor(v/2^s + 0.5)."""
    if s <= 0:
        return v << (-s)
    return (v + (1 << (s - 1))) >> s


def quantize(x, bits):
    """Real numbers in [-1, 1) -> `bits`-bit signed integers."""
    q = np.round(np.asarray(x) * (1 << (bits - 1))).astype(np.int64)
    return saturate(q, bits)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
@dataclass
class FixedConfig:
    in_bits: int = 12          # ADC word length
    phase_bits: int = 32       # NCO phase accumulator
    lut_addr_bits: int = 14    # phase bits used to address the sin/cos table
    lut_bits: int = 16         # sin/cos table word length
    data_bits: int = 16        # datapath word length (mixer, CIC, FIR outputs)
    coef_bits: int = 18        # FIR coefficient word length


# ---------------------------------------------------------------------------
# Building blocks
# ---------------------------------------------------------------------------
def nco_fcw(f, fs, phase_bits):
    """Frequency control word: phase increment per sample."""
    return int(round(f / fs * (1 << phase_bits))) % (1 << phase_bits)


def nco_luts(addr_bits, lut_bits):
    """cos and -sin tables. Amplitude 2^(lut_bits-1)-1 so they are symmetric."""
    k = np.arange(1 << addr_bits)
    a = (1 << (lut_bits - 1)) - 1
    theta = 2 * np.pi * k / (1 << addr_bits)
    cos_lut = np.round(a * np.cos(theta)).astype(np.int64)
    nsin_lut = np.round(-a * np.sin(theta)).astype(np.int64)
    return cos_lut, nsin_lut


def nco_mix(x_q, fcw, fc: FixedConfig):
    """Phase accumulator -> table lookup -> complex multiply -> round to data_bits."""
    n = np.arange(len(x_q), dtype=np.int64)
    phase = (fcw * n) & ((1 << fc.phase_bits) - 1)        # phase for sample n
    addr = phase >> (fc.phase_bits - fc.lut_addr_bits)   # truncate phase
    cos_lut, nsin_lut = nco_luts(fc.lut_addr_bits, fc.lut_bits)
    shift = fc.in_bits + fc.lut_bits - 1 - fc.data_bits
    i = round_shift(x_q * cos_lut[addr], shift)
    q = round_shift(x_q * nsin_lut[addr], shift)
    return saturate(i, fc.data_bits), saturate(q, fc.data_bits)


def cic_fixed(x, R, N, M, data_bits):
    """Hogenauer CIC decimator with wrap-around registers."""
    growth = N * int(np.ceil(np.log2(R * M)))
    w = data_bits + growth                    # register width
    y = x.astype(np.int64)
    for _ in range(N):                        # integrators at the high rate
        y = wrap(np.cumsum(y), w)
    y = y[R - 1::R]                           # decimate
    for _ in range(N):                        # combs at the low rate
        delayed = np.concatenate((np.zeros(M, dtype=np.int64), y[:-M]))
        y = wrap(y - delayed, w)
    # gain is (R*M)^N = 2^growth when R*M is a power of two
    return saturate(round_shift(y, growth), data_bits)


def quantize_coefs(h, coef_bits):
    return quantize(h, coef_bits)


def fir_decimate_fixed(x, hq, D, coef_bits, data_bits):
    """Integer FIR, keep every D-th output, round and saturate."""
    acc = np.convolve(x, hq)[:len(x)]         # full-precision accumulator
    acc = acc[::D]
    return saturate(round_shift(acc, coef_bits - 1), data_bits)


# ---------------------------------------------------------------------------
# Full fixed-point DDC
# ---------------------------------------------------------------------------
class DDCFixed:
    def __init__(self, cfg: DDCConfig = None, fc: FixedConfig = None):
        self.cfg = cfg or DDCConfig()
        self.fc = fc or FixedConfig()
        self.fcw = nco_fcw(self.cfg.f_center, self.cfg.fs_in, self.fc.phase_bits)
        self.h_cfir_q = quantize_coefs(design_cfir(self.cfg), self.fc.coef_bits)
        self.h_hb_q = quantize_coefs(design_halfband(self.cfg), self.fc.coef_bits)

    @property
    def f_nco_actual(self):
        """The NCO frequency actually produced by the integer FCW."""
        return self.fcw * self.cfg.fs_in / (1 << self.fc.phase_bits)

    def process(self, x_q):
        """x_q: integer input samples. Returns integer I and Q outputs."""
        c, fc = self.cfg, self.fc
        i, q = nco_mix(x_q, self.fcw, fc)
        out = []
        for v in (i, q):
            v = cic_fixed(v, c.cic_R, c.cic_N, c.cic_M, fc.data_bits)
            v = fir_decimate_fixed(v, self.h_cfir_q, 2, fc.coef_bits, fc.data_bits)
            v = fir_decimate_fixed(v, self.h_hb_q, 2, fc.coef_bits, fc.data_bits)
            out.append(v)
        return out[0], out[1]

    def process_float_units(self, x_q):
        """Same as process(), output scaled back to [-1, 1) as complex."""
        i, q = self.process(x_q)
        return (i + 1j * q) / (1 << (self.fc.data_bits - 1))