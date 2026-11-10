// ---------------------------------------------------------------------------
// fir_decim.v  --  time-multiplexed FIR decimator, one real channel
//
// Used twice in the DDC: for the CIC compensation FIR and the half-band.
//
// * One output is computed for every D input samples (at inputs 0, D, 2D...)
// * A single multiplier is re-used for all TAPS products (one per clock),
//   which is possible because the input rate is far below the clock rate.
//   Requirement: D input samples must take at least TAPS+1 clock cycles.
//   If they arrive faster, the sticky `overrun` flag is set.
// * Full-precision accumulator, then round (round-half-up) and saturate.
//
// Bit-exact with fir_decimate_fixed() in model/ddc_fixed.py.
// ---------------------------------------------------------------------------
module fir_decim #(
    parameter IN_W      = 16,
    parameter OUT_W     = 16,
    parameter COEF_W    = 18,
    parameter TAPS      = 31,
    parameter D         = 2,                 // decimation factor
    parameter COEF_FILE = "coefs.hex"
) (
    input  wire                     clk,
    input  wire                     rst,       // synchronous, active high
    input  wire                     in_valid,
    input  wire signed [IN_W-1:0]   in_data,
    output reg                      out_valid,
    output reg  signed [OUT_W-1:0]  out_data,
    output reg                      overrun    // sticky error flag
);

    localparam BUF_AW = $clog2(2 * TAPS);         // delay-line address bits
    localparam BUF_N  = 1 << BUF_AW;
    localparam K_W    = $clog2(TAPS + 1);
    localparam PH_W   = (D > 1) ? $clog2(D) : 1;
    localparam PROD_W = IN_W + COEF_W;
    localparam ACC_W  = PROD_W + $clog2(TAPS);
    localparam SH_W   = ACC_W - COEF_W + 2;

    // ---------------- memories ----------------
    reg signed [IN_W-1:0]   dline [0:BUF_N-1];    // circular delay line
    reg signed [COEF_W-1:0] coef  [0:TAPS-1];

    initial $readmemh(COEF_FILE, coef);

    // ---------------- control state ----------------
    reg [BUF_AW-1:0] wp;         // next write position
    reg [BUF_AW-1:0] base;       // position of the newest sample of this output
    reg [K_W-1:0]    k;          // tap index
    reg [K_W-1:0]    lim;        // samples available (zeros before start-up)
    reg [K_W-1:0]    nsamp;      // samples received so far (saturates at TAPS)
    reg [PH_W-1:0]   phase;
    reg              busy;

    // tap k multiplies coef[k] by x[n-k]; samples before the first are zero
    wire [BUF_AW-1:0]       raddr = base - k;
    wire signed [IN_W-1:0]  dsel  = (k < lim) ? dline[raddr] : {IN_W{1'b0}};

    // ---------------- datapath registers ----------------
    reg signed [PROD_W-1:0] prod;
    reg                     pv, pfirst, plast;
    reg signed [ACC_W-1:0]  acc, res;
    reg                     res_v;

    always @(posedge clk) begin
        if (rst) begin
            wp      <= {BUF_AW{1'b0}};
            nsamp   <= {K_W{1'b0}};
            phase   <= {PH_W{1'b0}};
            busy    <= 1'b0;
            pv      <= 1'b0;
            res_v   <= 1'b0;
            overrun <= 1'b0;
        end else begin
            // ---- multiply: one tap per clock ----
            pv <= busy;
            if (busy) begin
                prod   <= coef[k] * dsel;
                pfirst <= (k == 0);
                plast  <= (k == TAPS - 1);
                k      <= k + 1'b1;
                if (k == TAPS - 1)
                    busy <= 1'b0;
            end

            // ---- accumulate ----
            res_v <= 1'b0;
            if (pv) begin
                acc <= pfirst ? prod : acc + prod;
                if (plast) begin
                    res   <= pfirst ? prod : acc + prod;
                    res_v <= 1'b1;
                end
            end

            // ---- new input sample ----
            if (in_valid) begin
                dline[wp] <= in_data;
                wp        <= wp + 1'b1;
                nsamp     <= (nsamp == TAPS) ? nsamp : nsamp + 1'b1;
                phase     <= (phase == D - 1) ? {PH_W{1'b0}} : phase + 1'b1;
                if (phase == 0) begin             // this sample starts an output
                    if (busy)
                        overrun <= 1'b1;
                    busy <= 1'b1;
                    k    <= {K_W{1'b0}};
                    base <= wp;
                    lim  <= (nsamp == TAPS) ? nsamp : nsamp + 1'b1;
                end
            end
        end
    end

    // ---------------- round (drop COEF_W-1 bits) + saturate ----------------
    wire signed [ACC_W:0]  rnd = res + (1 <<< (COEF_W - 2));
    wire signed [SH_W-1:0] sh  = rnd >>> (COEF_W - 1);

    function signed [OUT_W-1:0] sat;
        input signed [SH_W-1:0] v;
        begin
            if (v > $signed({{(SH_W-OUT_W+1){1'b0}}, {(OUT_W-1){1'b1}}}))
                sat = {1'b0, {(OUT_W-1){1'b1}}};
            else if (v < $signed({{(SH_W-OUT_W+1){1'b1}}, {(OUT_W-1){1'b0}}}))
                sat = {1'b1, {(OUT_W-1){1'b0}}};
            else
                sat = v[OUT_W-1:0];
        end
    endfunction

    always @(posedge clk) begin
        if (rst)
            out_valid <= 1'b0;
        else
            out_valid <= res_v;
        out_data <= sat(sh);
    end

endmodule