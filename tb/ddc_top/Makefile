# cocotb Makefile for the complete DDC.   Run:  make   (takes about a minute)

REPO := $(abspath ../..)
MEM  := $(REPO)/rtl/mem

SIM           ?= icarus
TOPLEVEL_LANG ?= verilog

VERILOG_SOURCES += $(REPO)/rtl/nco_mixer.v
VERILOG_SOURCES += $(REPO)/rtl/cic_decim.v
VERILOG_SOURCES += $(REPO)/rtl/fir_decim.v
VERILOG_SOURCES += $(REPO)/rtl/ddc_top.v

COCOTB_TOPLEVEL      = ddc_top
COCOTB_TEST_MODULES  = test_ddc_top

COMPILE_ARGS += -Pddc_top.COS_FILE='"$(MEM)/nco_cos.hex"'
COMPILE_ARGS += -Pddc_top.NSIN_FILE='"$(MEM)/nco_nsin.hex"'
COMPILE_ARGS += -Pddc_top.CFIR_FILE='"$(MEM)/cfir_coefs.hex"'
COMPILE_ARGS += -Pddc_top.HB_FILE='"$(MEM)/hb_coefs.hex"'

include $(shell cocotb-config --makefiles)/Makefile.sim