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
| `doubler-fracn` | — | A reference-doubler duty error (CPPLL ref_doubler_duty_err) leaves the VCO a ripple at fref/2.  On an integer-N loop analyze() carries both of its effects -- the line (doubler_spur, within 0.1 dB of an oversampled run on three presets) and the charge pump's longer on-time (cp_doubler, jitter ratio within 0.2 % up to 2 % duty error).  On a fractional-N loop the DSM moves every divider edge by its residue, so that ripple is sampled at dithered instants and the quantisation residue folds into the band: deterministic, proportional to the duty error, largest at low offsets, and not modelled.  cppll_frac_38p4m_6g, 100k cycles: 166.6 fs becomes 177.0 / 226.2 / 463.5 fs at 0.1 / 0.2 / 0.5 %, 431.8 fs of it with every noise source off, while analyze() moves 188.2 -> 193.3 fs.  The time domain is the reference there; analyze() says so in a note.  Found by the dial audit: analyze() did not read the field at all. |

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
| `sspll_frac-lms-off` | `dsm-tonal` | 6.72 dB |
| `spll-fref-x0.5` | `ct-peaking` | 2.08 dB |
| `mdll-fref-x2.0` | `zoh-approx` | 3.45 dB |
| `adpll-intn-tdc-x4` | `tdc-dead-zone` | 13.91 dB |
| `adpll-tdc-ge` | `tdc-gain-error` | 19.94 dB |
| `adpll-intn-tdc-ge` | `tdc-gain-error` | 6.20 dB |
| `cppll_frac-doubler` | `doubler-fracn` | 8.45 dB |

## Dial audit — what one notch on every field found

Every configuration field of the seven reference presets is dialled
one notch and has to move the output it declares (`tests/field_dial_spec.py`,
checked by `tests/test_field_dial.py` in the sweep job).  An audit, not
a repair: nothing below is fixed, each entry is the evidence and the
impact, and the check named in it fails the day the behaviour changes.

| fields | read in both domains | conditional | one domain by design | refused by the config | findings | no notch |
|---|---|---|---|---|---|---|
| 283 | 182 | 44 | 29 | 19 | 7 | 2 |

*Conditional* fields act only with a partner field or a run option;
without it the same notch is checked to change nothing, bit for bit.
The 7 finding rows fall under the first 1 entries below;
the rest come from the other inventories the audit dialled (simulate()
options, corner axes, the preset table, config files).

*Vendored* says which downstream repositories carry a copy of the
affected file, read from their trees on 2026-12-05.  Nothing was
raised or changed downstream.

### `INERT` — fields accepted by an engine that can never use them

- **Kind:** never-read
- **Evidence:** One notch leaves analyze() and simulate() bit-identical for: ILCM osc.gain (ilcm.py never references it, while its config refuses nl1, nl2, pushing_hz_v, v_min and v_max as 'would have no effect'); ADPLL mode='tdc' bb_jitter_rms_s and bb_meta_window_s (BBPD-only; the same mode refuses div_pn_* for exactly this reason); osc.band_step_hz on the ADPLL, ILCM and MDLL (all three refuse n_bands > 1, so no band step can ever act).
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; a=m('ilcm_250m_12g'); b=m('ilcm_250m_12g',{'osc.gain':'5'}); print(a.simulate(4000,seed=1).jitter_fs == b.simulate(4000,seed=1).jitter_fs)"`
- **Impact:** Low on its own, but it is the 'reads correctly and does nothing' class: an ILCM corner sweep of Kvco is silently a no-op (see CORNER_AXES), and the three forms show a BBPD jitter box on a TDC loop.
- **Files:** `src/pllsim/arch/ilcm.py`, `src/pllsim/arch/adpll.py`, `src/pllsim/arch/mdll.py`
- **Vendored:** polar_tx (and fmcw_radar through it)
- **Held by:** SPEC rows with finding INERT

### `LFNOISE` — loop-filter resistor noise is in analyze() and in no engine

- **Kind:** single-domain
- **Evidence:** With every declared noise source turned off (oscillator, reference and divider at -300 dBc/Hz, pump or gm current noise at 1e-60 A^2/Hz, 1 F sampling capacitor) analyze() still reports the resistors' 4kTR -- 50.9 fs on cppll_19p2m_4p8g, 49.7 fs on sspll_19p2m_4p8g -- and simulate() reports 0.0005 fs and 0.00002 fs: no kernel draws it.  In the stock budgets the term is 258.30 -> 253.23 fs (CPPLL), 152.39 -> 144.07 fs (SSPLL) and 207.61 -> 206.26 fs (SPLL) of the linear total, at most 0.63 dB in any one bin, which is why the cross-domain sweep's 2-3 dB band never saw it.  Found fixing TEMP: raising the temperature moves the linear model's resistors and nothing in the run (sampler.temp_k x10 on the SSPLL: analyze() 152.4 -> 218.0 fs, simulate() 134.6 -> 142.2 fs, the latter exactly kT/C and gm alone).
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; o={'osc.pn_dbchz':'-300','osc.pn_floor_dbchz':'-300','ref_pn_dbchz':'-300','div_pn_dbchz':'-300','cp.noise_a2hz':'1e-60'}; p=m('cppll_19p2m_4p8g',o); print(p.analyze().jitter_fs, p.simulate(20000,seed=1).jitter_fs)"`
- **Impact:** The time domain of the three analog loops is 2-5 % low in rms jitter against its own linear model, and a hot corner widens it: the linear row now carries the resistors at temperature and a run at that corner does not.
- **Files:** `src/pllsim/arch/cppll.py`, `src/pllsim/arch/sspll.py`, `src/pllsim/arch/spll.py`
- **Vendored:** not vendored
- **Held by:** test_filter_resistor_noise_is_in_no_engine

### `R3NOISE` — the sampling loops' analyze() has no noise path for filt.r3

- **Kind:** ignored
- **Evidence:** sspll_19p2m_4p8g (r3 = 2 kOhm) and spll_100m_8g (r3 = 1.5 kOhm) run a third-order filter, and their noise breakdown has lf_r2 and no lf_r3; the CPPLL's has both (17.8 fs).  The CPPLL's own path evaluated on them gives 17.5 fs (152.39 -> 153.39 fs total) and 9.3 fs (207.61 -> 207.82 fs).  Found fixing TEMP, and not fixed there: it moves the linear headline of the nine sampling-loop presets.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; print(['lf_r3' in m(n).analyze().pn_breakdown for n in ('cppll_19p2m_4p8g','sspll_19p2m_4p8g','spll_100m_8g')])"`
- **Impact:** Under 1 % of the linear total on the stock presets; more with a large r3, since nothing bounds it.
- **Files:** `src/pllsim/arch/sspll.py`, `src/pllsim/arch/spll.py`
- **Vendored:** not vendored
- **Held by:** test_sampling_loops_have_no_r3_noise_path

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
