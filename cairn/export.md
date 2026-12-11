# Export (Verilog-AMS / RNM / RTL)

Current truth about `pllsim.export`.  Started 2026-12-11 because the first
time a generated RNM top was put through a Verilog compiler here, it did not
compile.

## What is verified here and what is not

- **RTL blocks** (`rtl/`): bit-true against their vectors in iverilog,
  `tests/test_export_rtl.py`.
- **Golden engines** (`rnm_golden.py`): pure Python.  The bang-bang one
  agrees with the simulation kernel on every cycle, noise and calibration
  off (`tests/test_adpll_bbpd_iir.py`); the others are only checked to lock.
- **RNM tops** (`rnm/tops.py`): text.  `tests/test_export_elaborate.py`
  parses instantiations and ports with regexes; nothing compiles a top, and
  the self-checking testbench each export ships has never been run in CI.

## Open: the RNM tops under a real compiler (seen 2026-12-11, not fixed)

Found while checking PR C's IIR text.  iverilog 12 is not an AMS simulator,
so the harness rewrites `wreal` as `wire real` (ports and testbench) and
runs the shipped testbench against the shipped `golden_rnm.csv`.  All 18
presets, 1024 cycles:

| tops | as exported | what it takes |
|---|---|---|
| ILCM, MDLL (4) | PASS | -- |
| every top with a MASH (7: cppll_frac, sspll_frac, spll_frac, adpll_bb and three bench ones) | does not elaborate: `frac_word` is not declared | `_mash_body` writes `frac_word`, the parameter is `FRAC_WORD`.  With the name replaced both bang-bang tops PASS; the other five then fail as below |
| ADPLL TDC (1) | FAIL from cycle 4 (`e_ui` -0.00259 against +0.00243) | `code = <real>;` rounds to nearest in Verilog (iverilog: 2.7 -> 3); the golden truncates and the comment beside it says truncation.  With `$rtoi(...)` it PASSes |
| CPPLL, SSPLL, SPLL (6 + the 5 above) | FAIL at cycle 0, fourth digit of `vctrl` / `perr` | not looked for.  Could be the tops, the golden engines, or this harness |

- The first two are properties of the Verilog text and hold in any
  simulator: identifiers are case-sensitive, and an implicit real-to-integer
  assignment rounds.
- Not established: the bang-bang DTC line `code = t_req*gain_corr/DTC_TRES
  + 0.5;` rounds a value that already carries +0.5.  The tops PASS anyway --
  a constant code offset moves nothing the testbench compares -- so that
  PASS says nothing about it.
- The harness is a few lines of substitution; made a test, it would have
  caught all of this.  `require_tool("iverilog")` is already how
  `test_export_rtl.py` asks for the compiler.
