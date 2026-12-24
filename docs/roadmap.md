# Roadmap — known gaps

**Generated** by `docs/gen_roadmap.py` against v0.9.7.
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
| `ct-approx` | — | CPPLL/SPLL analyze() is a continuous-time approximation; past UGB > fref/10 the sampled loop reads above it toward fref/4 (1.7 dB in the top comparison band at fref/9.6), and the time domain is the reference in that region. |
| `jitter-band-clip` | — | simulate() integrates jitter only to 0.45*fref (a reference-edge record shows nothing above it); analyze() integrates the full int_band.  The two headline jitter numbers cover different bands whenever int_band reaches past 0.45*fref. |
| `flicker-floor` | — | Synthesized flicker is only faithful above max(fref/n_settled, fref/65536); a comparison band starting below that floor compares the model against noise the run never generated. |
| `tuning-swing` | — | The analog loops' control-voltage law is unbounded unless OscConfig sets v_min/v_max: fout is reached wherever it needs the varactor to go.  Flagged when fout needs more than +/-1.5 V of travel from f0 (no single band spans that; the coarse bank is the physical answer) or, with a range set, lies outside it (the loop rails and never reaches fout).  The two domains agree here -- both follow the same law -- so this is a modelling-range statement, not a comparison tolerance. |
| `conditional-stability` | — | The open loop crosses unity gain more than once; phase margin at one crossing does not describe the loop and the linear jitter integral spans a non-small-signal region. |
| `bbpd-linearization` | +1.5 dB | The BBPD linear gain is a describing-function approximation; when the loop is quantization-dominated it over-predicts in-band noise by 2-4 dB and the time domain is the reference. |
| `dsm-tonal` | +1.5 dB | The linear model budgets the DSM/DTC residual as white noise (ShapedQuantization); the actual residual is deterministic and tonal, concentrated at frac-related offsets.  For near-rational fractions most of that power sits in tones outside (or at the edge of) the comparison band, so the in-band PSDs legitimately differ -- the frac_spur table is the deterministic complement the white budget stands in for. |
| `tdc-dead-zone` | — | An integer-N TDC loop with under half a TDC bin of RMS dither at the TDC (its jitter plus the loop's own phase error) parks inside one bin.  analyze()'s white t_res^2/12 term does not describe that, and simulate() can read up to ~20 dB more in band.  How much depends on the loop: the stock loop at integer-N (0.20 bin) measures +0.3 dB, the same loop with a 4x coarser TDC (0.05 bin) is pinned below.  A fractional FCW takes the loop out of it.  A chirp or two-point modulation sweeps the TDC across bins but does not dither it: under half a bin the quantization error repeats with the modulation, a simulate() note rather than a boundary because the PSD level still agrees (issue #80, correcting this statement's first version).  Reported from fmcw_radar, issue #76. |
| `dco-dither-white` | — | analyze()'s dco_quant takes the error of the DCO word's quantizer as white.  It is white while the word moves by a good part of an LSB: with first-order dither, 0.3 LSB RMS (under 1 dB of colour from there up, 1.6-2.8 dB at 0.15, 4-8.5 dB from 0.08 down); with plain rounding, 1 LSB.  Below that the dither repeats, its power gathers at the word's fraction times fref, and dco_quant reads several dB off in either direction -- 4.4 dB over from 0.03 to 0.1 fref and 2-3 dB under above 0.2 fref on the loop that showed it (polar_tx's LTE-20, unmodulated; with the measured colour in place of white the record is within 0.2 dB).  A bang-bang loop's word takes few values and is not white at any spread (1.6-7 dB).  Flagged where either holds and dco_quant is a fifth of the budget or more somewhere above fref/10.  A modulation that moves the word restores it. |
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
| `sspll_frac-lms-off` | `dsm-tonal` | 6.32 dB |
| `mdll-fref-x2.0` | `zoh-approx` | 3.45 dB |
| `adpll-intn-tdc-x4` | `tdc-dead-zone` | 13.91 dB |
| `adpll-tdc-ge` | `tdc-gain-error` | 19.94 dB |
| `adpll-intn-tdc-ge` | `tdc-gain-error` | 6.20 dB |
| `adpll-kdco-x16` | `dco-dither-white` | 3.23 dB |
| `cppll_frac-doubler` | `doubler-fracn` | 8.45 dB |

## Dial audit — what one notch on every field found

Every form field of the seven reference presets is dialled one notch
and has to move the output it declares (`tests/field_dial_spec.py`,
checked by `tests/test_field_dial.py` in the sweep job).  The entries
below are what is still open: each is the evidence and the impact, and
the check named in it fails the day the behaviour changes.

| form fields | read in both domains | conditional | one domain by design | refused by the config | findings | no notch | declared unused |
|---|---|---|---|---|---|---|---|
| 281 | 193 | 42 | 29 | 15 | 0 | 2 | 11 |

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

### `FINEINTERP` — between reference edges the fine record interpolates the oscillator's own noise

- **Kind:** wrong-quiet
- **Evidence:** The oscillator's phase noise is drawn once per reference period and, with fine_oversample = M, laid across the M sub-steps in equal parts.  A straight line between two edges has none of the random walk in between, so the fine record's spectrum of that noise is the continuous one times sinc^2(f/fref).  Oscillator only, sspll_19p2m_4p8g, 300k cycles, seed 1, M = 8, record over analyze(): -0.34 / -0.88 / -2.39 dB at fref/8, fref/4 and 0.4 fref (sinc^2: -0.22 / -0.91 / -2.42), then -13.2 / -18.2 / -20.7 dB at 1.5 / 2.5 / 3.5 fref (-13.5 / -17.9 / -20.8); cppll_19p2m_4p8g the same within 0.4 dB.  The reference-rate record of the same runs reads +0.18 / +0.92 / +2.32 dB at the first three -- 1/sinc^2, the aliasing a phase sampled once per edge really has -- so the two records sit either side of the model and neither is wrong about the edges.  In jitter, oscillator only, 200k cycles, mean of three seeds, M = 4 over M = 1: 0.974 (CPPLL, 73.2 against 75.2 fs), 0.952 (SSPLL, 59.3 against 62.3), 0.988 (SPLL); filter resistors only 0.981 / 0.959 / 1.001.  Stock presets, 100k cycles, seed 2: 260.0 -> 260.5 fs, 166.8 -> 163.5, 205.9 -> 207.1.  The loop itself is untouched: the cycle-rate records of an M = 1 and an M = 8 run of one seed differ by under 0.2 fs rms.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=lambda: m('sspll_19p2m_4p8g',{'sampler.temp_k':'1e-9','sampler.gm_noise_a2hz':'1e-60','ref_pn_dbchz':'-300'}); print(p().analyze().jitter_fs, p().simulate(200000,seed=1).jitter_fs, p().simulate(200000,seed=1,fine_oversample=4).jitter_fs)"`
- **Impact:** jitter_fs from a fine_oversample run reads the oscillator's and the filter resistors' share 1-5 % low, and a stock total up to 2 % low, although the band it integrates is M times wider; the note attached says only that ripple is included.  Spur readings are lines and are not affected.  A Brownian bridge added to the fine record between edges (it is zero at every edge, so no kernel changes) would supply the missing part; not done here.
- **Files:** `src/pllsim/arch/cppll.py`, `src/pllsim/arch/spll.py`, `src/pllsim/arch/sspll.py`, `src/pllsim/arch/base.py`
- **Vendored:** polar_tx (and fmcw_radar through it)
- **Held by:** test_fine_record_interpolates_the_oscillator_between_edges

### `ILCMWRAP` — the ILCM wraps its phase about the ideal grid, not about the injection it follows

- **Kind:** wrong-quiet
- **Evidence:** The injection realigns the oscillator toward the nearest edge, and the kernel finds that edge by wrapping the phase error at +/-pi.  It wraps the error against the ideal N*fref grid; the pulse arrives where the reference is, which is that grid plus the reference's own wander.  While the wander referred to the output stays under pi the two are the same thing.  Past it the oscillator -- correctly following the reference -- is half a turn from the ideal grid, every cycle is counted as a slip and the record is thrown a turn back.  ilcm_250m_12g, a made-up reference at -165 dBc/Hz rising 30 dB/dec below fref/64, 60k cycles, seed 1: the record peaks at 3.41 rad, 3038 slips are counted and the spectrum from four resolution bins to the corner reads 12.2 dB over analyze().  The same source 3 dB quieter peaks at 2.55 rad: no slip, +0.6 dB.  With the wrap taken about the injection instead (tried in a scratch copy, not merged) the first case reads 0 slips and +0.6 dB and the second is unchanged.  Found while checking ref_pn_slope (issue #97); the slope only makes the wander easy to produce -- a loud enough 10 dB/dec reference, or any slow reference phase excursion beyond half an output period (42 ps at 12 GHz), does the same.
- **Reproduce:** `python -c "from pllsim.guiutil import make_pll as m; p=lambda fl: m('ilcm_250m_12g',{'ref_pn_dbchz':fl,'ref_pn_fc':'3906250','ref_pn_slope':'30'}).simulate(60000,seed=1); print(p('-165').extra['slips'], p('-168').extra['slips'])"`
- **Impact:** An ILCM run whose reference wanders more than half an output period over the record reports thousands of cycle slips and a noise floor 10-17 dB too high, with nothing to say the loop was in fact locked.  No stock preset or realistic crystal reaches it in a record of ordinary length (10 M cycles of a -160 dBc/Hz, 2 kHz, 30 dB/dec source wander about 2 mrad, by the integral of its PSD); long drift runs and loud references do.  The fix is two lines but moves every ILCM record in the last bit (110.81044331324433 -> 110.8104433132443 fs on the stock preset), so it is its own change.
- **Files:** `src/pllsim/arch/ilcm.py`
- **Vendored:** not vendored
- **Held by:** test_ilcm_wraps_about_the_grid_not_the_injection

## Limits that are scope, not backlog

### No silicon correlation

Every benchmark is a published paper, not a part we taped out.  Un-published circuit parameters are labelled technology-plausible assumptions, so what is verified is architectural consistency, not point agreement with any one chip.  One measured phase-noise curve from our own silicon moves the tool from *architecturally* consistent to *process* consistent -- it is the single highest-value thing on this page and the only one the codebase cannot do for itself.

### v0.9.1 has no tag and never will

It was bumped and merged without release notes, so auto-release had nothing to act on.  Backfilling is impossible: a ref whose `.github/workflows/ci.yml` differs from the current one is refused to `GITHUB_TOKEN` by `git push` and by the refs API alike.  Its code is on main and shipped inside v0.9.2; `docs/release-notes/v0.9.1.md` is the record.

### The deck is QA'd by measurement, not by rendering

LibreOffice cannot load a pptx in this container -- not even an empty one -- so `docs/reports/qa_deck.py` measures wrapped text against its own box with real CJK font metrics and draws an approximate raster.  The overflow numbers are trustworthy (same string, same size, same box); the raster is not PowerPoint's layout and must not be used to judge final appearance.

### Coverage counts lines that ran, not answers that were checked

The physics is pinned by cross-domain comparison -- settled time-domain periodogram against the linear model, 2-3 dB band-averaged -- not by the percentage.  Raising coverage is not the same as raising confidence, and the 88% floor exists to catch a module losing its tests, nothing more.
