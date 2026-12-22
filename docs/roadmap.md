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
| `cppll-ugb-x1.6` | `ct-knee` | 4.33 dB |
| `cppll-ugb-x1.9` | `ct-knee` | 5.58 dB |
| `cppll-pm45` | `ct-filter-shape` | 2.57 dB |
| `cppll-fine-m8` | `engine-pulse-shape` | 2.78 dB |
| `sspll_frac-lms-off` | `dsm-tonal` | 6.72 dB |
| `spll-fref-x0.5` | `ct-peaking` | 2.08 dB |
| `mdll-fref-x2.0` | `zoh-approx` | 3.45 dB |
| `adpll-intn-tdc-x4` | `tdc-dead-zone` | 13.91 dB |
| `adpll-tdc-ge` | `tdc-gain-error` | 19.94 dB |
| `adpll-intn-tdc-ge` | `tdc-gain-error` | 6.20 dB |
| `cppll_frac-doubler` | `doubler-fracn` | 8.45 dB |

## Dial audit — what one notch on every field found

Every form field of the seven reference presets is dialled one notch
and has to move the output it declares (`tests/field_dial_spec.py`,
checked by `tests/test_field_dial.py` in the sweep job).  The entries
below are what is still open: each is the evidence and the impact, and
the check named in it fails the day the behaviour changes.

| form fields | read in both domains | conditional | one domain by design | refused by the config | findings | no notch | declared unused |
|---|---|---|---|---|---|---|---|
| 272 | 182 | 44 | 29 | 15 | 0 | 2 | 11 |

*Conditional* fields act only with a partner field or a run option;
without it the same notch is checked to change nothing, bit for bit.
*Declared unused* fields are on no form: their architecture's config
says it can never use them (`unused_fields()`), and they are dialled
past the form to hold that -- both domains bit-identical, or the
config's refusal (`docs/config-reference.md`, "Not on the form").
No form field is a finding any more; the entries below come
from the other inventories the audit dialled (simulate() options,
corner axes, the preset table, config files).

*Vendored* says which downstream repositories carry a copy of the
affected file, read from their trees on 2026-12-05.  Nothing was
raised or changed downstream.

### `SSREC` — the SSPLL engine records a phase that is not the output phase at any instant

- **Kind:** wrong-quiet
- **Evidence:** The kernel advances the phase the sampler sees with the frequency it held through the cycle, samples, updates the frequency, and then advances the *recorded* phase with the new frequency and the same oscillator increment: record[n] = sampled phase[n] + 2 pi (f[n] - fout) Tref, the phase one period ahead without that period's noise.  For a source entering at the detector that is a one-cycle shift and costs nothing; for phase appearing at the VCO it subtracts, below the loop bandwidth, a fraction 2 pi f_ugb / fref of it -- 0.284 on sspll_19p2m_4p8g, i.e. -2.90 dB.  Measured there with only the oscillator left on (200k cycles, seed 1): record -2.95 dB against analyze() from f_ugb/10 to f_ugb/2, 57.0 fs against 74.3 fs in one band; the phase at the sampling instant, rebuilt from the same run's own outputs (phase_err_out - 2 pi (freq_out - fout)/fref), reads +0.08 dB and 75.4 fs.  A noise-free run with a 1e-4 rad tone on the VCO gives -3.04 / -2.99 / -2.30 dB at 100 / 400 / 1600 kHz for the record and 0.00 dB at all three for the rebuilt phase.  Stock, all five SSPLL presets: record 0.910-0.941 of the model's same-band jitter, rebuilt phase 1.004-1.010.  With the record advanced on the frequency the cycle ran at (two lines, tried in a scratch copy and not applied) the oscillator-only run reads 74.4 fs and the five stock presets 0.993-1.009 of the model, worst band 0.35-0.41 dB where it is 0.73-1.14 dB now.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; import numpy as np; p=m('sspll_19p2m_4p8g',{'sampler.temp_k':'1e-9','sampler.gm_noise_a2hz':'1e-60','ref_pn_dbchz':'-300'}); s=p.simulate(200000,seed=1); r=s.phase_err_out-2*np.pi*(s.freq_out-p.cfg.fout)/p.cfg.fref; print(p.analyze().jitter_fs, s.jitter_fs, np.std(s.phase_err_out[50000:])/np.std(r[50000:]))"`
- **Impact:** Every SSPLL time-domain jitter is 6-9 % low on the stock presets and 25 % low for the oscillator's and the filter resistors' share of it; this is most of what the SSPLL's simulate/analyze ratio (0.89-0.93) has been.  The model is the one that is right here.  Fixing the record moves every SSPLL time-domain number.
- **Files:** `src/pllsim/arch/sspll.py`
- **Vendored:** not vendored
- **Held by:** test_sspll_record_is_a_period_ahead_of_its_own_noise

### `VHOLD` — the default analog engines hold the end-of-cycle control voltage for the whole period

- **Kind:** wrong-quiet
- **Evidence:** At fine_oversample = 1 the CPPLL, SPLL and SSPLL kernels set the VCO frequency from the control voltage read once, at the end of the cycle, and hold it.  A VCO integrates the ripple the charge leaves on its way from C2 to C1; with a filter time constant near Tref a hold sees part of it.  Loop gain of the hold over that of a VCO integrating continuously (both exact, from the filter matrices, at f_ugb/10): 0.807 on cppll_19p2m_4p8g, 0.908 on spll_100m_8g, 0.67 on sspll_19p2m_4p8g, 0.82-0.88 on the fractional presets, 0.999 on bench_dadalt03 -- it follows the filter's time constants against Tref, not f_ugb/fref.  The continuous-time gain analyze() uses on the CPPLL and SPLL is within 2e-4 of the integrating one, so there the model is right and the run has less loop gain: oscillator only, f_ugb/10..f_ugb/2, run over model +1.93 dB (the hold predicts +1.87) and +0.91 dB (+0.88); a noise-free tone on the CPPLL's VCO follows the hold's 1/(1+G) to 0.1 dB at seven frequencies and misses the model's by 2.0 dB below the bandwidth.  The SSPLL's analyze() uses the same hold (charge_tf_z), so its two domains agree with each other and both carry 0.67 of the loop gain a real VCO would have.  The stock comparison does not see any of it: in band the reference and pump dominate, and their closed-loop gain is N whatever the loop gain is.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=m('cppll_19p2m_4p8g',{'cp.temp_k':'1e-9','cp.noise_a2hz':'1e-60','ref_pn_dbchz':'-300','div_pn_dbchz':'-300'}); print(p.analyze().jitter_fs, p.simulate(200000,seed=1).jitter_fs)"`
- **Impact:** Oscillator and filter-resistor noise inside the bandwidth read 10 % high in rms on the stock CPPLL run and 5 % on the SPLL's; the pinned CPPLL 'CT knee' gaps (cppll-ugb-x1.6, x1.9, pm45) were attributed to the continuous-time model and have not been re-examined against this.  fine_oversample > 1 integrates the ripple and would be the way out, but its record has a problem of its own (FINEDIV); with that one removed in a scratch copy the stock CPPLL reads 256.4 fs at 4x against the model's 257.2, and 243.3 at 1x.
- **Files:** `src/pllsim/arch/cppll.py`, `src/pllsim/arch/spll.py`, `src/pllsim/arch/sspll.py`
- **Vendored:** not vendored
- **Held by:** test_default_engines_hold_the_control_voltage

### `FINEDIV` — with noise on, the fine record's jitter is several times the cycle-rate record's

- **Kind:** wrong-quiet
- **Evidence:** Oscillator only, 100k cycles, seed 2.  cppll_19p2m_4p8g: 81.6 fs at fine_oversample = 1 (analyze() 74.5), then 325.6 / 487.3 / 559.3 fs at 2 / 4 / 8.  sspll_19p2m_4p8g: 56.1 fs, then 554.6 / 856.6 / 1013.3.  spll_100m_8g: 51.7, then 72.4 / 86.8 / 90.1.  It is not ripple -- the same runs with noise off read 0.24 fs and 0.00 fs -- and it is not the wider band: 479.6 of the CPPLL's 487.3 fs sits between 1 kHz and 100 kHz, where the loop should be suppressing the oscillator hardest.  Stock presets at 4x: 243 -> 572 fs, 139 -> 878 fs, 197 -> 227 fs, under a note that says the difference is intra-period ripple.  Cause: with fine_oversample > 1 the recorded phase integrates all M sub-samples of the frequency while the divider edge (CPPLL, SPLL) and the sampled phase (SSPLL) still advance on the last one alone, so the loop regulates a phase the record is not.  Advanced on the mean of the sub-samples instead (three lines a kernel, tried on the CPPLL and SSPLL in a scratch copy and not applied) the oscillator-only 4x reading is 73.2 fs on the CPPLL and its stock one 256.4 fs -- analyze() says 74.5 and 257.2 -- and 41.2 / 149.6 fs on the SSPLL, which still has SSREC.  Found while checking that the filter resistors reach the fine record.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=m('cppll_19p2m_4p8g',{'cp.temp_k':'1e-9','cp.noise_a2hz':'1e-60','ref_pn_dbchz':'-300','div_pn_dbchz':'-300'}); print([p.simulate(100000,seed=2,fine_oversample=k).jitter_fs for k in (1,2,4,8)])"`
- **Impact:** jitter_fs from a fine_oversample run with noise on is not usable on the three analog loops, and the note attached to it gives the wrong reason.  The spur readings the option exists for are taken with the record's lines, not its integral, and are not shown to be affected.
- **Files:** `src/pllsim/arch/cppll.py`, `src/pllsim/arch/spll.py`, `src/pllsim/arch/sspll.py`
- **Vendored:** not vendored
- **Held by:** test_fine_record_jitter_is_not_the_cycle_rate_jitter

## Limits that are scope, not backlog

### No silicon correlation

Every benchmark is a published paper, not a part we taped out.  Un-published circuit parameters are labelled technology-plausible assumptions, so what is verified is architectural consistency, not point agreement with any one chip.  One measured phase-noise curve from our own silicon moves the tool from *architecturally* consistent to *process* consistent -- it is the single highest-value thing on this page and the only one the codebase cannot do for itself.

### v0.9.1 has no tag and never will

It was bumped and merged without release notes, so auto-release had nothing to act on.  Backfilling is impossible: a ref whose `.github/workflows/ci.yml` differs from the current one is refused to `GITHUB_TOKEN` by `git push` and by the refs API alike.  Its code is on main and shipped inside v0.9.2; `docs/release-notes/v0.9.1.md` is the record.

### The deck is QA'd by measurement, not by rendering

LibreOffice cannot load a pptx in this container -- not even an empty one -- so `docs/reports/qa_deck.py` measures wrapped text against its own box with real CJK font metrics and draws an approximate raster.  The overflow numbers are trustworthy (same string, same size, same box); the raster is not PowerPoint's layout and must not be used to judge final appearance.

### Coverage counts lines that ran, not answers that were checked

The physics is pinned by cross-domain comparison -- settled time-domain periodogram against the linear model, 2-3 dB band-averaged -- not by the percentage.  Raising coverage is not the same as raising confidence, and the 88% floor exists to catch a module losing its tests, nothing more.
