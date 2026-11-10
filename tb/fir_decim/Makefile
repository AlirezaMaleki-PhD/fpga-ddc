# cocotb Makefile for the FIR decimator testbench.
#   make              -> test with the CIC compensation FIR coefficients
#   make FILTER=hb    -> test with the half-band coefficients

REPO := $(abspath ../..)
FILTER ?= cfir
export FILTER

SIM           ?= icarus
TOPLEVEL_LANG ?= verilog
SIM_BUILD      = sim_build_$(FILTER)

VERILOG_SOURCES     += $(REPO)/rtl/fir_decim.v
COCOTB_TOPLEVEL      = fir_decim
COCOTB_TEST_MODULES  = test_fir_decim

COMPILE_ARGS += -Pfir_decim.COEF_FILE='"$(REPO)/rtl/mem/$(FILTER)_coefs.hex"'

include $(shell cocotb-config --makefiles)/Makefile.sim