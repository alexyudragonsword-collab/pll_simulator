# Export (Verilog-AMS / RNM / RTL)

Current truth about `pllsim.export`.  Started 2026-12-11, when the first
generated RNM top put through a Verilog compiler here did not compile.

## What is verified here and what is not

- **RTL blocks** (`rtl/`): bit-true against their vectors in iverilog,
  `tests/test_export_rtl.py`.
- **RNM tops** (`rnm/tops.py`): compiled with the testbench the export
  ships and compared with the golden table the export ships, every column,
  every cycle -- `tests/test_export_rnm_cosim.py` (iverilog; 24 s).  All 18
  presets, 30 variants the presets do not reach, and all 261 dial-audit rows
  (each configuration field a notch on).
- **Golden engines** (`rnm_golden.py`): pure Python.  The bang-bang one
  agrees with the simulation kernel on every cycle, noise and calibration
  off (`tests/test_adpll_bbpd_iir.py`); the others are checked to lock and
  to start in the band they initialise for (`tests/test_export_golden.py`).
- **RNM block library** (`rnm/blocks.py`): compiles; the DTC block's delay
  is checked against `blocks.dtc.DTC.delay()` to 1 fs.  The LF and VCO
  blocks have no behavioural check.
- **Not verified:** the `ams/` electrical flavour (no simulator here reads
  it), and every `EN_NOISE` branch (`$rdist_normal` is AMS-only; iverilog
  runs the tops because the branch is constant-false).

## The harness (contains: pitfall)

iverilog 12 is not an AMS simulator; the one thing in the RNM text it does
not know is the `wreal` net type.  `_for_iverilog` rewrites those
declarations as `wire real`, folding a port's net type into its port
declaration, and a test checks that nothing else differs.

- The substitution must skip `//` comments: the block library's port
  comments say "wreal", and a regex that reads them reports the VCO and DTC
  blocks as broken.  (It did, for one run.)
- A constant DTC code offset moves nothing a bang-bang testbench compares:
  the bang-bang tops PASSed with the DTC INL hard-coded to zero and with
  the code rounded twice.  A PASS covers the columns compared, no more.
  The variants use a 20-40 ps INL there so that it does flip decisions.
- Python's `round()` is ties-to-even.  A Verilog implicit real-to-integer
  assignment rounds ties away from zero, `$rtoi` truncates, `$floor(x+0.5)`
  takes ties up.  A bang-bang filter with dyadic gains and the DCO dither
  off lands on exact halves every few cycles.  `formatting.PY_ROUND`.

## What the compiler showed (fixed 2026-12-12)

| what | effect as exported | fix |
|---|---|---|
| `_mash_body` wrote `frac_word`; the parameter is `FRAC_WORD` | 7 of 18 presets did not elaborate | the name |
| loop-filter `B` exported as `Ad @ b`, then applied before `Ad` | every CPPLL/SSPLL/SPLL top off its table from cycle 0 (4th digit of `vctrl`) | export `b`; the step is `Ad (x + b dq)` as `lf_impulse` |
| TDC `code = <real>;` | rounds; the golden truncates.  `e_ui` wrong sign at cycle 4 | `$rtoi` |
| DTC `code = x + 0.5;` (tops and the DTC block) | rounds a value that already has the half: one code high half the time | `py_round` |
| DCO word `$floor(otw + 0.5)` with dither off | ties up; the engines take ties to even | `py_round` |
| DTC INL sine hard-coded to 0 in the SSPLL, SPLL and bang-bang tops | top without the INL its golden has | from the config, as the CPPLL top did |
| DTC INL polynomial in no top | same | Horner in the order `dtc_inl_s` takes |
| coarse band and control-voltage rails in no analog top | top in "band f0", unclamped; golden clamped | `F_BAND`, `V_LO`, `V_HI`, emitted only when set |
| golden engines: filter initialised for the centre band, law evaluated in band 0 | table starts one band step off its own operating point | `centre_band()`, the band `Oscillator` starts in |

Stock exports: 16 of 20 tops and the DTC block change text; no golden table
changes; the simulation library is untouched (192/192 fingerprints).

## Open

- The golden engines leave out what their docstring lists (noise, band
  search, supply ripple, doubler) and more that it does not: ADPLL word
  rails, pulling, pushing, the bang-bang metastability window, TDC INL,
  LMS calibration.  Top and golden agree on all of it, and neither says so
  in the export report.  Not measured: which fields make golden and
  `simulate(noise=False)` part ways.
- The bang-bang RTL leg emits no DLF block (the TDC one does).
