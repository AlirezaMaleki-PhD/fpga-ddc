# cocotb Makefile for the NCO + mixer testbench
# Run from this folder:   make
# First generate the tables once from the repo root:  python model/gen_rtl_data.py

REPO := $(abspath ../..)

SIM           ?= icarus
TOPLEVEL_LANG ?= verilog

VERILOG_SOURCES     += $(REPO)/rtl/nco_mixer.v
COCOTB_TOPLEVEL      = nco_mixer
COCOTB_TEST_MODULES  = test_nco_mixer

# Tell the RTL where the sin/cos table files are (absolute paths)
COMPILE_ARGS += -Pnco_mixer.COS_FILE='"$(REPO)/rtl/mem/nco_cos.hex"'
COMPILE_ARGS += -Pnco_mixer.NSIN_FILE='"$(REPO)/rtl/mem/nco_nsin.hex"'

include $(shell cocotb-config --makefiles)/Makefile.sim