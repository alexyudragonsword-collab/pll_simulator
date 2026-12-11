# Roadmap — known gaps

**Generated** by `docs/gen_roadmap.py` against v0.9.6.
Every number here is measured at generation time, not remembered.

This is a register of what is known to be missing, not a schedule.  A
roadmap of intentions is the documentation most likely to go stale, and
this project has already spent two releases repairing stale docs — so
each entry says what is true today and what would close it.

## Type checking

2 paths are in the `mypy` gate (`pyproject.toml`).
Nothing in `src/pllsim` is outside it: `export/` and `webgui/`
were the last two out, fixed and gated together.  A future
exclusion goes in this generator's `TYPE_CANDIDATES` so its cost
is measured, not remembered.

## Coverage

The floor is 88% (`[tool.coverage.report]`).  Two places where the
number needs reading rather than raising:

- **`guiqt/page_analysis.py`, ~59%** — FitPage's file-dialog branches need a GUI file picker to reach.
- **`webgui/Home.py` and `webgui/_common.py`, 0%** — **Not** untested.  AppTest execs each page rather than importing it, so coverage attributes none of the 23 tests that drive them, and the pages under `webgui/pages/` do not appear in the report at all.  Do not 'fix' this with a test that merely imports them.

## Cross-domain model boundaries

Where the linear model and the time-domain engine legitimately
diverge.  Each boundary has a runtime warning note (all three GUIs
show it), a machine-readable predicate, and — where the divergence
is bounded — a tolerance allowance the sweep grants only while the
flag is active.  Source of truth: `pllsim.validation.BOUNDARIES`;
enforced by `tests/test_cross_domain_sweep.py` on every push.

| code | allowance | statement |
|---|---|---|
| `ct-approx` | +5.5 dB | CPPLL/SPLL analyze() is a continuous-time approximation; past UGB > fref/10 the sampled loop's peaking deviates from it, and the time domain is the reference in that region. |
| `jitter-band-clip` | — | simulate() integrates jitter only to 0.45*fref (a reference-edge record shows nothing above it); analyze() integrates the full int_band.  The two headline jitter numbers cover different bands whenever int_band reaches past 0.45*fref. |
| `flicker-floor` | — | Synthesized flicker is only faithful above max(fref/n_settled, fref/65536); a comparison band starting below that floor compares the model against noise the run never generated. |
| `tuning-swing` | — | The analog loops' control-voltage law is unbounded unless OscConfig sets v_min/v_max: fout is reached wherever it needs the varactor to go.  Flagged when fout needs more than +/-1.5 V of travel from f0 (no single band spans that; the coarse bank is the physical answer) or, with a range set, lies outside it (the loop rails and never reaches fout).  The two domains agree here -- both follow the same law -- so this is a modelling-range statement, not a comparison tolerance. |
| `conditional-stability` | — | The open loop crosses unity gain more than once; phase margin at one crossing does not describe the loop and the linear jitter integral spans a non-small-signal region. |
| `bbpd-linearization` | +1.5 dB | The BBPD linear gain is a describing-function approximation; when the loop is quantization-dominated it over-predicts in-band noise by 2-4 dB and the time domain is the reference. |
| `dsm-tonal` | +1.5 dB | The linear model budgets the DSM/DTC residual as white noise (ShapedQuantization); the actual residual is deterministic and tonal, concentrated at frac-related offsets.  For near-rational fractions most of that power sits in tones outside (or at the edge of) the comparison band, so the in-band PSDs legitimately differ -- the frac_spur table is the deterministic complement the white budget stands in for. |
| `tdc-dead-zone` | — | An integer-N TDC loop with under half a TDC bin of RMS dither at the TDC (its jitter plus the loop's own phase error) parks inside one bin.  analyze()'s white t_res^2/12 term does not describe that, and simulate() can read up to ~20 dB more in band.  How much depends on the loop: the stock loop at integer-N (0.20 bin) measures +0.3 dB, the same loop with a 4x coarser TDC (0.05 bin) is pinned below.  A fractional FCW takes the loop out of it.  A chirp or two-point modulation sweeps the TDC across bins but does not dither it: under half a bin the quantization error repeats with the modulation, a simulate() note rather than a boundary because the PSD level still agrees (issue #80, correcting this statement's first version).  Reported from fmcw_radar, issue #76. |
| `tdc-gain-error` | — | A TDC gain error left uncalibrated.  On a fractional channel analyze() models it to first order: a sawtooth one period long (frac_spur lines; the strongest within 0.4 dB of simulate() for |ge| <= 0.1 on the stock loop, 1.4 dB on a loop whose in-band lines are high harmonics) and a wrap-noise term (tdc_gain_wrap; between the lines the two domains agree within 0.7 dB up to |ge| = 0.1 and part by 3-5 dB at 0.2).  This comparison is of noise against a PSD that also holds those lines, and the lines are in the spur table, not in the total -- so a band with a line in it reads high by the line (pinned below at ge = 0.05), which is the comparison's limit rather than the model's.  On an integer channel the gain error is a step in the detector at the lock point: nonlinear, sign-dependent, and not modelled (pinned below; -0.05 on the same loop reads under 1 dB).  Found by the dial audit: analyze() did not read the field at all. |

## Cross-domain gaps — pinned here, re-measured on every push

Confirmed points where the deviation exceeds the flagged allowance.
Each is pinned at its measured worst-band value (120k cycles, seed
1); the sweep fails if a re-measurement drifts more than the slack
in either direction — getting better is also a failure, because it
means this register no longer describes the tool.

| point | family | pinned |
|---|---|---|
| `cppll-fref-x0.5` | `ct-peaking` | 3.87 dB |
| `cppll-ugb-x1.6` | `ct-knee` | 5.26 dB |
| `cppll-ugb-x1.9` | `ct-knee` | 6.54 dB |
| `cppll-pm45` | `ct-filter-shape` | 3.90 dB |
| `cppll-fine-m8` | `engine-pulse-shape` | 2.78 dB |
| `cppll_frac-fref-x0.5` | `dsm-tonal` | 3.90 dB |
| `sspll_frac-stock` | `dsm-tonal` | 6.84 dB |
| `sspll_frac-fref-x0.5` | `dsm-tonal` | 4.40 dB |
| `sspll_frac-fref-x2.0` | `dsm-tonal` | 9.32 dB |
| `sspll_frac-near-int` | `dsm-tonal` | 6.79 dB |
| `spll-fref-x0.5` | `ct-peaking` | 2.08 dB |
| `mdll-fref-x2.0` | `zoh-approx` | 3.45 dB |
| `adpll-intn-tdc-x4` | `tdc-dead-zone` | 13.91 dB |
| `adpll-tdc-ge` | `tdc-gain-error` | 19.94 dB |
| `adpll-intn-tdc-ge` | `tdc-gain-error` | 6.20 dB |

## Dial audit — what one notch on every field found

Every configuration field of the seven reference presets is dialled
one notch and has to move the output it declares (`tests/field_dial_spec.py`,
checked by `tests/test_field_dial.py` in the sweep job).  An audit, not
a repair: nothing below is fixed, each entry is the evidence and the
impact, and the check named in it fails the day the behaviour changes.

| fields | read in both domains | conditional | one domain by design | refused by the config | findings | no notch |
|---|---|---|---|---|---|---|
| 282 | 172 | 40 | 36 | 19 | 13 | 2 |

*Conditional* fields act only with a partner field or a run option;
without it the same notch is checked to change nothing, bit for bit.
The 13 finding rows fall under the first 4 entries below;
the rest come from the other inventories the audit dialled (simulate()
options, corner axes, the preset table, config files).

*Vendored* says which downstream repositories carry a copy of the
affected file, read from their trees on 2026-12-05.  Nothing was
raised or changed downstream.

### `IIR` — dlf.iir_lambdas acts in analyze() only when mode='dtc_bbpd'

- **Kind:** single-domain
- **Evidence:** adpll_bb_100m_10g, dlf.iir_lambdas () -> (0.1,): analyze() phase margin 82.8 -> 42.1 deg, jitter 153.88 -> 144.73 fs ((0.02,): 14.6 deg, 251.97 fs); simulate(200000, seed=1) is bit-identical, 140.69 fs for all three.  adpll_bbpd_kernel takes dlf_alpha and dlf_rho and no IIR state; the TDC kernel has the IIR (same edit there: simulate 103.38 -> 242.08 fs).
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=m('adpll_bb_100m_10g',{'dlf.iir_lambdas':'(0.02,)'}); print(p.analyze().loop.pm_deg, p.simulate(200000,seed=1).jitter_fs)"`
- **Impact:** A bang-bang loop designed with an IIR pole reads 14.6 deg of margin in the linear model and the stock loop in the time domain; the two domains describe different circuits and nothing says so.
- **Files:** `src/pllsim/arch/adpll.py`
- **Vendored:** polar_tx (and fmcw_radar through it)
- **Held by:** SPEC row ADPLL:dtc_bbpd dlf.iir_lambdas

### `NL` — osc.nl1 / nl2 act in simulate() only on the SSPLL and SPLL

- **Kind:** single-domain
- **Evidence:** spll_100m_8g, osc.nl1 0 -> 0.5 (Kvco at the operating point x1.73): analyze() unchanged, 207.61 fs, PM 68.7 deg; simulate(200000, seed=1) 196.17 -> 34203 fs with 'loop never reached the configured fout'.  One notch (0.1): simulate 196.17 -> 210.79 fs, analyze unchanged.  sspll_19p2m_4p8g: 134.60 -> 140.34 (0.1) -> 160.57 fs (0.5), analyze 152.39 fs throughout.  The CPPLL linearises at the operating point (OscConfig.kvco_at; same edit: UGB 948 -> 1351 kHz); sspll.py and spll.py use the nominal gain.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=m('spll_100m_8g',{'osc.nl1':'0.5'}); print(p.analyze().jitter_fs, p.simulate(200000,seed=1).jitter_fs)"`
- **Impact:** A tuning-law nonlinearity changes the loop gain; the linear model of two architectures does not see it, and reports a stable 69-degree loop for one that does not lock in the time domain.
- **Files:** `src/pllsim/arch/sspll.py`, `src/pllsim/arch/spll.py`
- **Vendored:** not vendored
- **Held by:** SPEC rows SSPLL/SPLL osc.nl1, osc.nl2

### `DBL` — ref_doubler_duty_err acts in simulate() only

- **Kind:** single-domain
- **Evidence:** cppll_19p2m_4p8g, ref_doubler_duty_err 0 -> 0.02: simulate(200000, seed=1) reports a spur at fref/2 = 9.6 MHz of -2.0 dBc and 235.35 -> 268.44 fs; analyze() is identical (258.30 fs, spurs: ref_spur -102.3 dBc only).
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=m('cppll_19p2m_4p8g',{'ref_doubler_duty_err':'0.02'}); print(p.analyze().spurs_analytic, p.simulate(200000,seed=1).spurs_fft)"`
- **Impact:** The fref/2 spur is the whole point of the field and the spur table of the linear model does not contain it.
- **Files:** `src/pllsim/arch/cppll.py`
- **Vendored:** not vendored
- **Held by:** SPEC row CPPLL ref_doubler_duty_err

### `INERT` — fields accepted by an engine that can never use them

- **Kind:** never-read
- **Evidence:** One notch leaves analyze() and simulate() bit-identical for: ILCM osc.gain (ilcm.py never references it, while its config refuses nl1, nl2, pushing_hz_v, v_min and v_max as 'would have no effect'); ADPLL mode='tdc' bb_jitter_rms_s and bb_meta_window_s (BBPD-only; the same mode refuses div_pn_* for exactly this reason); osc.band_step_hz on the ADPLL, ILCM and MDLL (all three refuse n_bands > 1, so no band step can ever act).
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; a=m('ilcm_250m_12g'); b=m('ilcm_250m_12g',{'osc.gain':'5'}); print(a.simulate(4000,seed=1).jitter_fs == b.simulate(4000,seed=1).jitter_fs)"`
- **Impact:** Low on its own, but it is the 'reads correctly and does nothing' class: an ILCM corner sweep of Kvco is silently a no-op (see CORNER_AXES), and the three forms show a BBPD jitter box on a TDC loop.
- **Files:** `src/pllsim/arch/ilcm.py`, `src/pllsim/arch/adpll.py`, `src/pllsim/arch/mdll.py`
- **Vendored:** polar_tx (and fmcw_radar through it)
- **Held by:** SPEC rows with finding INERT

### `VDD` — the corner vdd axis still moves no reported number

- **Kind:** never-read
- **Evidence:** Corner.vdd acts by shifting osc.f0 through pushing_hz_v.  All 18 presets have pushing_hz_v = 0, so SS_125C_0.9V and FF_-40C_1.1V carry a supply that does nothing.  With pushing set (cppll_19p2m_4p8g, 10 MHz/V, vdd 0.9) the report row is still identical -- jitter 258.304313 fs, the number the original vdd defect was found by -- because a shifted f0 changes no analyze() output under a linear tuning law.  It moves only with osc.nl1 set as well (283.95 -> 284.39 fs) or when the shift trips the tuning-swing note (pushing 2 GHz/V).
- **Reproduce:** `python -c "from pllsim.corners import Corner, corner_report as r; from pllsim.guiutil import make_pll as m; o={'osc.pushing_hz_v':'1e7'}; print(r(m('cppll_19p2m_4p8g',o),[Corner('a'),Corner('b',vdd=0.9)]))"`
- **Impact:** The corner names promise a supply corner.  The axis was repaired once (it used to touch no equation) and is still unreadable in every stock report.
- **Files:** `src/pllsim/corners.py`
- **Vendored:** not vendored
- **Held by:** test_corner_axis

### `TEMP` — the corner temperature does not reach the CPPLL's resistor noise

- **Kind:** never-read
- **Evidence:** cppll_19p2m_4p8g, Corner(temp_c=125): row identical, 258.304313 fs.  The loop-filter resistors are built as ResistorNoise(r_ohm=...) with the default 300 K; they contribute 47.7 fs (r2) and 17.8 fs (r3) of 258.3 fs and should rise 1.23 dB from 27 to 125 C.  The sampling loops have a temp_k field and do move (sspll_19p2m_4p8g 152.390 -> 152.585 fs).
- **Reproduce:** `python -c "from pllsim.corners import Corner, corner_report as r; from pllsim.guiutil import make_pll as m; print(r(m('cppll_19p2m_4p8g'),[Corner('a'),Corner('b',temp_c=125.0)]))"`
- **Impact:** SS_125C and SF_125C run the CPPLL's thermal noise at room temperature.
- **Files:** `src/pllsim/corners.py`, `src/pllsim/arch/cppll.py`
- **Vendored:** not vendored
- **Held by:** test_corner_axis

### `CORNERF0` — the corner f0 axis is invisible for the ILCM and MDLL

- **Kind:** never-read
- **Evidence:** Corner(f0=0.97) on ilcm_250m_12g and mdll_150m_2p4g: report row identical.  Their simulate() reads osc.f0 as the free-running error (one notch on osc.f0 moves the run), but corner_report calls analyze() with its default f_free_error = 0.  3 % of 12 GHz is 360 MHz against a 75 MHz lock range.  Related, and to be designed with it: the ILCM's analytic spur for a given f_free_error ignores ftl (-16.8 dBc at 36 MHz with the FTL on or off, while simulate() with the FTL on nulls the error).  analyze() now notes an error past the lock range (it used to return +3.2 dBc at 360 MHz in silence).
- **Reproduce:** `python -c "from pllsim.corners import Corner, corner_report as r; from pllsim.guiutil import make_pll as m; print(r(m('ilcm_250m_12g'),[Corner('a'),Corner('b',f0=0.97)]))"`
- **Impact:** For an injection-locked multiplier the free-running error is the first-order corner sensitivity, and the corner table shows it immune.
- **Files:** `src/pllsim/corners.py`, `src/pllsim/arch/ilcm.py`, `src/pllsim/arch/mdll.py`
- **Vendored:** not vendored
- **Held by:** test_corner_axis

### `INV` — where the inventory and the code disagree

- **Kind:** inventory
- **Evidence:** (1) CPPLLConfig.lock_detect (blocks.lockdetect.LockDetectConfig: window_s, count, down_weight) and FracConfig.dtc_lut_cal are None in all 18 presets, so no form, config file or reference page can set them -- while docs/gen_config_reference.py carries a 'lock_detect' group heading that never renders.  The detector itself works (all three fields are readable at window_s = 10 ps).  (2) adpll_100m_10g and adpll_bb_100m_10g are 10.0503 GHz presets (FCW 100.503); the other 16 names match their configs within 0.2 %.  Issue #76 traced a blind spot to exactly this: every TDC-ADPLL test point derived from a preset that is fractional under an integer-looking name.
- **Reproduce:** `python -c "from pllsim import presets as p; print(p.adpll_100m_10g().cfg.fout, [n for n,f in p.ALL_PRESETS.items() if f().cfg.__dict__.get('lock_detect')])"`
- **Impact:** None changes a number.  Recorded because the reference page is the inventory this audit trusts, and these are the places it is not the code.
- **Files:** `docs/gen_config_reference.py`, `src/pllsim/presets.py`
- **Vendored:** not vendored
- **Held by:** test_fields_no_form_can_reach, test_preset_names_match_their_configs

## Limits that are scope, not backlog

### No silicon correlation

Every benchmark is a published paper, not a part we taped out.  Un-published circuit parameters are labelled technology-plausible assumptions, so what is verified is architectural consistency, not point agreement with any one chip.  One measured phase-noise curve from our own silicon moves the tool from *architecturally* consistent to *process* consistent -- it is the single highest-value thing on this page and the only one the codebase cannot do for itself.

### v0.9.1 has no tag and never will

It was bumped and merged without release notes, so auto-release had nothing to act on.  Backfilling is impossible: a ref whose `.github/workflows/ci.yml` differs from the current one is refused to `GITHUB_TOKEN` by `git push` and by the refs API alike.  Its code is on main and shipped inside v0.9.2; `docs/release-notes/v0.9.1.md` is the record.

### The deck is QA'd by measurement, not by rendering

LibreOffice cannot load a pptx in this container -- not even an empty one -- so `docs/reports/qa_deck.py` measures wrapped text against its own box with real CJK font metrics and draws an approximate raster.  The overflow numbers are trustworthy (same string, same size, same box); the raster is not PowerPoint's layout and must not be used to judge final appearance.

### Coverage counts lines that ran, not answers that were checked

The physics is pinned by cross-domain comparison -- settled time-domain periodogram against the linear model, 2-3 dB band-averaged -- not by the percentage.  Raising coverage is not the same as raising confidence, and the 88% floor exists to catch a module losing its tests, nothing more.
