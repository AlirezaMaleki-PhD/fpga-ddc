// ---------------------------------------------------------------------------
// nco_mixer.v  --  NCO + complex mixer (first stage of the DDC)
//
//   out_i + j*out_q = in_data * exp(-j*2*pi*phase/2^PHASE_W)
//
// * 32-bit phase accumulator, advanced by FCW once per valid input sample
// * phase truncated to ADDR_W bits to address cos / -sin tables (block RAM)
// * products rounded (round-half-up) and saturated to OUT_W bits
//
// Latency: 4 clock cycles from in_valid to out_valid.
// Bit-exact with nco_mix() in model/ddc_fixed.py.
// ---------------------------------------------------------------------------
module nco_mixer #(
    parameter IN_W      = 12,             // input sample width
    parameter PHASE_W   = 32,             // phase accumulator width
    parameter ADDR_W    = 14,             // table address width
    parameter LUT_W     = 16,             // table word width
    parameter OUT_W     = 16,             // output width
    parameter COS_FILE  = "nco_cos.hex",
    parameter NSIN_FILE = "nco_nsin.hex"
) (
    input  wire                     clk,
    input  wire                     rst,        // synchronous, active high
    input  wire [PHASE_W-1:0]       fcw,        // frequency control word
    input  wire                     in_valid,
    input  wire signed [IN_W-1:0]   in_data,
    output reg                      out_valid,
    output reg  signed [OUT_W-1:0]  out_i,
    output reg  signed [OUT_W-1:0]  out_q
);

    localparam PROD_W = IN_W + LUT_W;             // full product width
    localparam SHIFT  = IN_W + LUT_W - 1 - OUT_W; // bits dropped when rounding
    localparam SH_W   = PROD_W + 1 - SHIFT;       // width after the shift

    // ---------------- sin/cos tables (inferred as block RAM) ----------------
    reg signed [LUT_W-1:0] cos_lut  [0:(1<<ADDR_W)-1];
    reg signed [LUT_W-1:0] nsin_lut [0:(1<<ADDR_W)-1];

    initial begin
        $readmemh(COS_FILE,  cos_lut);
        $readmemh(NSIN_FILE, nsin_lut);
    end

    // ---------------- stage 1: phase accumulator ----------------
    reg [PHASE_W-1:0]       phase;
    reg [ADDR_W-1:0]        addr1;
    reg signed [IN_W-1:0]   x1;
    reg                     v1;

    always @(posedge clk) begin
        if (rst) begin
            phase <= {PHASE_W{1'b0}};
            v1    <= 1'b0;
        end else begin
            v1 <= in_valid;
            if (in_valid) begin
                addr1 <= phase[PHASE_W-1 -: ADDR_W];   // top ADDR_W bits
                x1    <= in_data;
                phase <= phase + fcw;
            end
        end
    end

    // ---------------- stage 2: table read ----------------
    reg signed [LUT_W-1:0]  cos2, nsin2;
    reg signed [IN_W-1:0]   x2;
    reg                     v2;

    always @(posedge clk) begin
        cos2  <= cos_lut[addr1];
        nsin2 <= nsin_lut[addr1];
        x2    <= x1;
        v2    <= rst ? 1'b0 : v1;
    end

    // ---------------- stage 3: multiply ----------------
    reg signed [PROD_W-1:0] prod_i3, prod_q3;
    reg                     v3;

    always @(posedge clk) begin
        prod_i3 <= x2 * cos2;
        prod_q3 <= x2 * nsin2;
        v3      <= rst ? 1'b0 : v2;
    end

    // ---------------- stage 4: round + saturate ----------------
    // round-half-up: (p + 2^(SHIFT-1)) >>> SHIFT
    wire signed [PROD_W:0] rnd_i = prod_i3 + (1 <<< (SHIFT-1));
    wire signed [PROD_W:0] rnd_q = prod_q3 + (1 <<< (SHIFT-1));
    wire signed [SH_W-1:0] sh_i  = rnd_i >>> SHIFT;
    wire signed [SH_W-1:0] sh_q  = rnd_q >>> SHIFT;

    function signed [OUT_W-1:0] sat;
        input signed [SH_W-1:0] v;
        begin
            if (v > $signed({{(SH_W-OUT_W+1){1'b0}}, {(OUT_W-1){1'b1}}}))
                sat = {1'b0, {(OUT_W-1){1'b1}}};          // +max
            else if (v < $signed({{(SH_W-OUT_W+1){1'b1}}, {(OUT_W-1){1'b0}}}))
                sat = {1'b1, {(OUT_W-1){1'b0}}};          // -max
            else
                sat = v[OUT_W-1:0];
        end
    endfunction

    always @(posedge clk) begin
        out_i     <= sat(sh_i);
        out_q     <= sat(sh_q);
        out_valid <= rst ? 1'b0 : v3;
    end

endmodule