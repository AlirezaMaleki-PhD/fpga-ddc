# FPGA Digital Down-Converter (DDC)

A complete, parameterized **digital down-converter** in Verilog: NCO + complex mixer,
CIC decimator, CIC-compensation FIR and half-band FIR, taking a 12-bit real signal at
**100 MSPS** down to 16-bit complex baseband at **1.5625 MSPS** (decimation 64).

The design was developed the way production DSP hardware is:

1. **Floating-point reference model** (Python) to design the filters and set the spec
2. **Fixed-point word-length study** to choose every bit width from measured SFDR / SQNR
3. **Bit-exact fixed-point model** that mirrors the hardware arithmetic exactly
4. **RTL** (Verilog-2005), verified **bit-for-bit** against the model with cocotb + Icarus Verilog

![RTL output spectrum](docs/rtl_output_spectrum.png)

*Spectrum of the RTL simulation output: a +150 kHz tone is recovered with 86.8 dBc SFDR,
and a full-scale blocker 2 MHz away is completely removed.*

---

## Architecture

```mermaid
flowchart LR
    X["x[n]<br/>12-bit real<br/>100 MSPS"] --> M["NCO + mixer<br/>32-bit phase<br/>16k-entry sin/cos"]
    M -- "I/Q 16-bit<br/>100 MSPS" --> C["CIC<br/>R=16, N=5<br/>36-bit regs"]
    C -- "6.25 MSPS" --> F["CFIR<br/>31 taps, /2<br/>droop compensation"]
    F -- "3.125 MSPS" --> H["Half-band<br/>31 taps, /2"]
    H --> Y["y[m]<br/>16-bit I/Q<br/>1.5625 MSPS"]
```

| Block | Implementation highlights |
|---|---|
| **NCO + mixer** | 32-bit phase accumulator (0.023 Hz resolution), 14-bit phase → block-RAM cos/−sin tables, 4-stage pipeline |
| **CIC decimator** | Hogenauer structure, no multipliers. 36-bit registers rely on two's-complement wrap-around. Pipelined integrators with a compensating decimation phase so the output stays bit-exact |
| **FIR decimators** | One module used for both filters. **Time-multiplexed**: a single multiplier per channel computes all 31 taps, using the 32 clocks available per output. Sticky `overrun` flag if the input rate is too high |

## Results

| Metric | Spec | Achieved |
|---|---|---|
| Passband | ±600 kHz | ±600 kHz, **0.01 dB** ripple |
| Alias rejection | ≥ 64 dB | **65.3 dB** (with 18-bit quantised coefficients) |
| SFDR | ≥ 80 dBc | **86.8 dBc** (RTL simulation) |
| SQNR vs. floating point | ≥ 70 dB | **73.5 dB** |
| RTL vs. fixed-point model | bit-exact | **bit-exact** on all tests |



### Resource utilization (Yosys, Xilinx 7-series)

Synthesized with `synth_xilinx -family xc7` ([`syn/run_yosys.sh`](syn/run_yosys.sh)).
Percentages are for the smallest common Artix-7 part, the **XC7A35T**.

| Resource | Used | XC7A35T | Where it goes |
|---|---|---|---|
| LUTs (logic) | 1,652 | 20,800 (8%) | adders (CIC, accumulators), control, rounding/saturation |
| LUTs as RAM (RAM64M) | 24 | — | FIR circular delay lines (4 × 64 × 16 bit) |
| Flip-flops | 1,787 | 41,600 (4%) | mostly the 36-bit CIC registers (2 × 16 × 36 ≈ 1,150) |
| DSP48E1 | **6** | 90 (7%) | 2 for the mixer + **1 per FIR channel**, thanks to time-multiplexing |
| Block RAM (RAMB18) | 30 | 100 (30%) | two 16k × 16-bit sin/cos tables |

Without time-multiplexing, the four 31-tap FIRs would need ~124 multipliers: more than
the whole XC7A35T has. The largest remaining cost is the NCO tables, which a quarter-wave
table would cut by about 4×.

*Yosys reports resources only. Timing closure at 100 MHz in Vivado is the next step.*




### Frequency response (floating-point design)

![Overall response](docs/float_response.png)

The CFIR's passband is shaped as the inverse of the CIC droop, so the cascade is flat to 0.01 dB.

## Fixed-point word-length study

Every bit width was chosen from a sweep, not by guesswork
([`model/run_fixed_study.py`](model/run_fixed_study.py)):

![Word-length study](docs/fixed_study.png)

* **NCO address bits → SFDR** rises ~6 dB/bit (phase-truncation spurs). 12 bits gives
  76 dBc and fails the spec; **14 bits gives 87 dBc**.
* **Datapath width → SQNR**: on its own it improves ~6 dB/bit, but in the full design it
  plateaus at 16 bits. An early version used 12-bit NCO addressing and its SQNR was stuck
  at 61 dB no matter how wide the datapath. The study showed **the NCO, not the datapath,
  was the bottleneck**, and fixing it there gained 13 dB at almost no hardware cost.
* **Coefficient width → stopband**: 18 bits reaches the floating-point design and exactly
  matches the 18-bit input port of a Xilinx DSP48E1 multiplier.

| Signal | Format |
|---|---|
| Input | 12-bit signed |
| NCO | 32-bit phase, 14-bit table address, 16-bit table |
| Datapath | 16-bit signed |
| CIC registers | 36-bit (16 + 5·log₂16) |
| FIR coefficients | 18-bit signed |
| Rounding | round-half-up + saturation at every stage output |

## Verification

Each block has its own cocotb testbench that compares the RTL with the bit-exact Python
model on every sample, including corner cases:

| Testbench | What it checks |
|---|---|
| `tb/nco_mixer` | 20 MHz tone; random full-scale data with random FCW and random input gaps (phase must only advance on valid samples) |
| `tb/cic_decim` | Full-scale DC (proves the bit-growth calculation); random full-scale data that wraps the integrators thousands of times; tone rejection |
| `tb/fir_decim` | Impulse response; random data with gaps; worst-case input pattern that forces saturation (run for both CFIR and half-band) |
| `tb/ddc_top` | Whole chain: tone + blocker (spectrum and SFDR), random data with gaps |

## Repository layout

```
model/   Python: floating-point model, bit-exact fixed-point model, word-length study,
         generator for the RTL table/coefficient files
rtl/     Verilog: nco_mixer.v, cic_decim.v, fir_decim.v, ddc_top.v
rtl/mem/ generated sin/cos tables and filter coefficients ($readmemh format)
tb/      cocotb testbenches, one folder per block
docs/    plots used in this README
```

## Running it

Requirements: Python 3, Icarus Verilog, cocotb ≥ 2.0.

```bash
pip install -r requirements.txt

python model/run_float.py          # floating-point design + plots
python model/run_fixed_study.py    # word-length study + plot
python model/gen_rtl_data.py       # regenerate rtl/mem/*.hex

cd tb/nco_mixer && make && cd ../..
cd tb/cic_decim && make && cd ../..
cd tb/fir_decim && make && make FILTER=hb && cd ../..
cd tb/ddc_top   && make            # full chain, ~10 s
```

## Possible extensions

* Exploit coefficient symmetry (pre-adder) and the half-band's zero taps to halve the MAC cycles
* Quarter-wave sin/cos table (4× less block RAM)
* Phase dithering to spread NCO truncation spurs
* AXI-Stream interfaces and run-time programmable FCW / decimation