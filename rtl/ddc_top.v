// ---------------------------------------------------------------------------
// ddc_top.v  --  complete digital down-converter
//
//   in_data (12-bit real, 100 MSPS)
//     -> nco_mixer                 -> I, Q   (16-bit, 100 MSPS)
//     -> cic_decim   x2 (I, Q)     R=16      (6.25 MSPS)
//     -> fir_decim   x2 CFIR       /2        (3.125 MSPS)
//     -> fir_decim   x2 half-band  /2        (1.5625 MSPS)
//   out_i, out_q (16-bit)
//
// Bit-exact with DDCFixed.process() in model/ddc_fixed.py.
// ---------------------------------------------------------------------------
module ddc_top #(
    parameter IN_W      = 12,
    parameter DATA_W    = 16,
    parameter PHASE_W   = 32,
    parameter ADDR_W    = 14,
    parameter LUT_W     = 16,
    parameter COEF_W    = 18,
    parameter CIC_R     = 16,
    parameter CIC_N     = 5,
    parameter TAPS      = 31,
    parameter COS_FILE  = "nco_cos.hex",
    parameter NSIN_FILE = "nco_nsin.hex",
    parameter CFIR_FILE = "cfir_coefs.hex",
    parameter HB_FILE   = "hb_coefs.hex"
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire [PHASE_W-1:0]        fcw,
    input  wire                      in_valid,
    input  wire signed [IN_W-1:0]    in_data,
    output wire                      out_valid,
    output wire signed [DATA_W-1:0]  out_i,
    output wire signed [DATA_W-1:0]  out_q,
    output wire                      overrun     // any FIR ran out of time
);

    // ---------------- NCO + mixer ----------------
    wire                     mix_v;
    wire signed [DATA_W-1:0] mix_i, mix_q;

    nco_mixer #(
        .IN_W(IN_W), .PHASE_W(PHASE_W), .ADDR_W(ADDR_W), .LUT_W(LUT_W),
        .OUT_W(DATA_W), .COS_FILE(COS_FILE), .NSIN_FILE(NSIN_FILE)
    ) u_mix (
        .clk(clk), .rst(rst), .fcw(fcw),
        .in_valid(in_valid), .in_data(in_data),
        .out_valid(mix_v), .out_i(mix_i), .out_q(mix_q)
    );

    // ---------------- CIC (I and Q) ----------------
    wire                     cic_v, cic_v_q;
    wire signed [DATA_W-1:0] cic_i, cic_q;

    cic_decim #(.IN_W(DATA_W), .OUT_W(DATA_W), .R(CIC_R), .N(CIC_N)) u_cic_i (
        .clk(clk), .rst(rst), .in_valid(mix_v), .in_data(mix_i),
        .out_valid(cic_v), .out_data(cic_i)
    );
    cic_decim #(.IN_W(DATA_W), .OUT_W(DATA_W), .R(CIC_R), .N(CIC_N)) u_cic_q (
        .clk(clk), .rst(rst), .in_valid(mix_v), .in_data(mix_q),
        .out_valid(cic_v_q), .out_data(cic_q)
    );

    // ---------------- CIC compensation FIR, /2 (I and Q) ----------------
    wire                     cfir_v, cfir_v_q, cfir_ovr_i, cfir_ovr_q;
    wire signed [DATA_W-1:0] cfir_i, cfir_q;

    fir_decim #(.IN_W(DATA_W), .OUT_W(DATA_W), .COEF_W(COEF_W), .TAPS(TAPS),
                .D(2), .COEF_FILE(CFIR_FILE)) u_cfir_i (
        .clk(clk), .rst(rst), .in_valid(cic_v), .in_data(cic_i),
        .out_valid(cfir_v), .out_data(cfir_i), .overrun(cfir_ovr_i)
    );
    fir_decim #(.IN_W(DATA_W), .OUT_W(DATA_W), .COEF_W(COEF_W), .TAPS(TAPS),
                .D(2), .COEF_FILE(CFIR_FILE)) u_cfir_q (
        .clk(clk), .rst(rst), .in_valid(cic_v_q), .in_data(cic_q),
        .out_valid(cfir_v_q), .out_data(cfir_q), .overrun(cfir_ovr_q)
    );

    // ---------------- half-band, /2 (I and Q) ----------------
    wire hb_v_q, hb_ovr_i, hb_ovr_q;

    fir_decim #(.IN_W(DATA_W), .OUT_W(DATA_W), .COEF_W(COEF_W), .TAPS(TAPS),
                .D(2), .COEF_FILE(HB_FILE)) u_hb_i (
        .clk(clk), .rst(rst), .in_valid(cfir_v), .in_data(cfir_i),
        .out_valid(out_valid), .out_data(out_i), .overrun(hb_ovr_i)
    );
    fir_decim #(.IN_W(DATA_W), .OUT_W(DATA_W), .COEF_W(COEF_W), .TAPS(TAPS),
                .D(2), .COEF_FILE(HB_FILE)) u_hb_q (
        .clk(clk), .rst(rst), .in_valid(cfir_v_q), .in_data(cfir_q),
        .out_valid(hb_v_q), .out_data(out_q), .overrun(hb_ovr_q)
    );

    assign overrun = cfir_ovr_i | cfir_ovr_q | hb_ovr_i | hb_ovr_q;

endmodule