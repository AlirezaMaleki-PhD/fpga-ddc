# cocotb Makefile for the CIC decimator testbench.   Run:  make

REPO := $(abspath ../..)

SIM           ?= icarus
TOPLEVEL_LANG ?= verilog

VERILOG_SOURCES     += $(REPO)/rtl/cic_decim.v
COCOTB_TOPLEVEL      = cic_decim
COCOTB_TEST_MODULES  = test_cic_decim

include $(shell cocotb-config --makefiles)/Makefile.sim