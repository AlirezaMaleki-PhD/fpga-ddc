// ---------------------------------------------------------------------------
// cic_decim.v  --  CIC decimator (Hogenauer), one real channel
//
// * N integrators at the input rate, N combs at the output rate (M = 1)
// * Register width W = IN_W + N*log2(R): the registers are allowed to
//   overflow -- two's-complement wrap-around makes the final result exact
// * Output = comb result / R^N, rounded (round-half-up) and saturated
//
// Integrators are pipelined (each stage adds the *previous* register value
// of the stage before it), which delays the integrator output by N-1
// samples. The decimation point is shifted by the same amount, so the
// output is identical to cic_fixed() in model/ddc_fixed.py.
// ---------------------------------------------------------------------------
module cic_decim #(
    parameter IN_W  = 16,      // input width
    parameter OUT_W = 16,      // output width
    parameter R     = 16,      // decimation factor (power of two)
    parameter N     = 5        // number of stages
) (
    input  wire                     clk,
    input  wire                     rst,        // synchronous, active high
    input  wire                     in_valid,
    input  wire signed [IN_W-1:0]   in_data,
    output reg                      out_valid,
    output reg  signed [OUT_W-1:0]  out_data
);

    localparam G     = N * $clog2(R);           // bit growth
    localparam W     = IN_W + G;                // register width
    localparam CAP   = (N - 1) % R;             // decimation phase
    localparam CNT_W = (R > 1) ? $clog2(R) : 1;

    // ---------------- integrators (input rate) ----------------
    // ix holds the N+1 stage inputs side by side: stage k uses ix[k*W +: W].
    // (A flat vector instead of a wire array keeps every tool happy.)
    wire [(N+1)*W-1:0] ix;
    assign ix[W-1:0] = {{(W-IN_W){in_data[IN_W-1]}}, in_data};   // sign-extend

    genvar g;
    generate
        for (g = 0; g < N; g = g + 1) begin : g_integ
            reg signed [W-1:0] acc;
            always @(posedge clk) begin
                if (rst)
                    acc <= {W{1'b0}};
                else if (in_valid)
                    acc <= acc + $signed(ix[g*W +: W]);   // wraps on overflow
            end
            assign ix[(g+1)*W +: W] = acc;
        end
    endgenerate

    // ---------------- decimation: keep 1 of every R samples ----------------
    reg [CNT_W-1:0]     cnt;
    reg                 skip_first;             // first capture would be a 0
    reg signed [W-1:0]  cap;
    reg                 cap_valid;

    always @(posedge clk) begin
        if (rst) begin
            cnt        <= {CNT_W{1'b0}};
            skip_first <= 1'b1;
            cap_valid  <= 1'b0;
        end else begin
            cap_valid <= 1'b0;
            if (in_valid) begin
                cnt <= (cnt == R - 1) ? {CNT_W{1'b0}} : cnt + 1'b1;
                if (cnt == CAP) begin
                    if (skip_first)
                        skip_first <= 1'b0;
                    else begin
                        cap       <= ix[N*W +: W];   // last integrator output
                        cap_valid <= 1'b1;
                    end
                end
            end
        end
    end

    // ---------------- combs (output rate) ----------------
    wire [(N+1)*W-1:0] cx;                      // comb k input: cx[k*W +: W]
    wire [N:0]         cv;
    assign cx[W-1:0] = cap;
    assign cv[0]     = cap_valid;

    generate
        for (g = 0; g < N; g = g + 1) begin : g_comb
            reg signed [W-1:0] dly, y;
            reg                v;
            always @(posedge clk) begin
                if (rst) begin
                    dly <= {W{1'b0}};
                    y   <= {W{1'b0}};
                    v   <= 1'b0;
                end else begin
                    v <= cv[g];
                    if (cv[g]) begin
                        dly <= cx[g*W +: W];
                        y   <= $signed(cx[g*W +: W]) - dly;   // y[m] = x[m] - x[m-1]
                    end
                end
            end
            assign cx[(g+1)*W +: W] = y;
            assign cv[g+1]          = v;
        end
    endgenerate

    // ---------------- divide by R^N = 2^G, round, saturate ----------------
    localparam SH_W = W + 1 - G;
    wire signed [W:0]      rnd = $signed(cx[N*W +: W]) + (1 <<< (G - 1));
    wire signed [SH_W-1:0] sh  = rnd >>> G;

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
            out_valid <= cv[N];
        out_data <= sat(sh);
    end

endmodule