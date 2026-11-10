"""
Generate the data files the Verilog needs, from the fixed-point model:

    rtl/mem/nco_cos.hex     NCO cosine table
    rtl/mem/nco_nsin.hex    NCO minus-sine table
    rtl/mem/cfir_coefs.hex  CIC compensation FIR coefficients
    rtl/mem/hb_coefs.hex    half-band coefficients

Values are two's complement, one per line, in hex ($readmemh format).

Usage (from the repo root):
    python model/gen_rtl_data.py
"""

import os

from ddc_fixed import DDCFixed, FixedConfig, nco_luts

MEM = os.path.join(os.path.dirname(__file__), "..", "rtl", "mem")


def write_hex(name, values, bits):
    digits = (bits + 3) // 4
    mask = (1 << bits) - 1
    path = os.path.join(MEM, name)
    with open(path, "w") as f:
        for v in values:
            f.write(f"{int(v) & mask:0{digits}x}\n")
    print(f"  wrote rtl/mem/{name:16s} ({len(values)} values, {bits}-bit)")


def main():
    os.makedirs(MEM, exist_ok=True)
    fc = FixedConfig()
    ddc = DDCFixed(fc=fc)

    cos_lut, nsin_lut = nco_luts(fc.lut_addr_bits, fc.lut_bits)
    write_hex("nco_cos.hex", cos_lut, fc.lut_bits)
    write_hex("nco_nsin.hex", nsin_lut, fc.lut_bits)
    write_hex("cfir_coefs.hex", ddc.h_cfir_q, fc.coef_bits)
    write_hex("hb_coefs.hex", ddc.h_hb_q, fc.coef_bits)

    print(f"\nNCO frequency control word for {ddc.cfg.f_center/1e6:.3f} MHz: "
          f"{ddc.fcw} (0x{ddc.fcw:08x})")


if __name__ == "__main__":
    main()