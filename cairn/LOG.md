# Project Cairn Log

This file records substantive progress in reverse-chronological order — newest entry at the top, right below this line. Keep each entry short — summary and pointer only; conclusions settle into `cairn/<topic>.md`.

## 2026-12-26 · The CPPLL takes the pump's waveform at the reference rate

- `m_os == 1` drives the filter with `cp_segments` (one source for |dt|,
  then both for t_reset) through a new kernel, `lf_drive_once`: the
  reference-rate run is the oversampled run read once, on every loop.
- Against the oversampled engine: pull-in 4e-4..1e-3 -> 2e-12..7e-9;
  fref/2 at the edges under a doubler, Da Dalt -126.41 -> -120.5845 dBc
  (fine: -120.5845); same seed with noise, Da Dalt 0.255 -> 1e-4 fs.
- Against the model's edge expression, mismatch off: the gap goes as the
  duty error (Da Dalt 0.466 / 0.046 / 0.0045 dB); the old wide pulse was
  5.6 dB off at any size.  The old impulse met it to 0.004 dB by sharing
  its picture; now 0.021.
- Stock jitter moves 6e-7, 1.6e-7, -4.5e-4 (Da Dalt); sampling loops and
  every oversampled run are bit-identical.
- Cost: interpreted x1.2-1.4 on two presets, x0.36 on Da Dalt; compiled
  x0.5-0.7 on Da Dalt, the others inside timing noise.  State in real
  modes, constants in one packed array (13 array arguments: 143 ns; one: 40).
- Found, older: two CPPLL runs sit 4-8 ulp of absolute time apart.  26
  mutations red.  Tests 2166 -> 2425.  Merged as #114.  ->
  `cairn/cross-domain.md` ("The charge pump takes ..."), `tests/test_pump_once.py`.

## 2026-12-26 · Sampling loops: the period's filter step is built once

- A gm pulse has the same start and width every period, so the step is
  linear with fixed coefficients: `LoopFilter.pulse_step` builds them,
  `lf_fixed_pulse` applies them.  SSPLL and SPLL reference-rate branches
  evaluate no exponential per period, with or without a pulse delay.
- Interpreted: x1.6-2.6 faster without a delay, x3.3-6.5 with one
  (sspll_19p2m 0.90 -> 0.40 s per 65k; 0.37 before #112).  Compiled:
  x1.0-1.6 / x1.3-2.0.  Timing noise in the session was +-20 %.
- Same step: old and new both within 1e-15 V of 50-digit arithmetic.  Runs
  move by rounding -- SSPLL records 3e-12..2.5e-11 rad, SPLL 5e-9..1.5e-7
  (the SPLL's own floor: one ulp of one coefficient moves it 1e-9).  The
  CPPLL is untouched and bit-identical.
- Not rounding: the old `max(pulse_width, 1e-12)` guard lost charge below
  1 ps of width; gone.  No stock pulse is under 150 ps.
- Correction to the entry below: `lf_pulse`'s narrow-pulse accuracy is up
  to 1.3e-9 per volt at widths 1e-8..1e-7 of the period, not 5e-14.
- Cython host build (3.10): 19 cases bit-identical.  13 mutations red.
  Tests 2052 -> 2166.  Merged as #113.  -> `cairn/cross-domain.md` ("A
  fixed pulse makes a step that is built once"), `tests/test_fixed_pulse.py`.

## 2026-12-26 · `lf_pulse` loses its impulse branch; the CPPLL keeps the impulse, on purpose

- The kernel no longer turns a pulse under 2 % of the period into an
  impulse at its start.  The sampling loops take their gm pulse at its
  width: reference rate against fine 8 went from 2e-4..1e-3 to under 6e-9
  on five SSPLLs (0.10 -> 3e-7 fs with noise); the zero-delay seam is
  gone.  Stock SSPLL jitter moves 0.008-0.037 %.
- The CPPLL does not follow.  Its pump's waveform is two parts and neither
  an impulse nor one wide pulse is that (pull-in 1.44e-3 / 1.15e-3; fref/2
  under a doubler 0.016 / 0.031 dB off).  It keeps the impulse, written in
  `arch/cppll.py`; three CPPLL and three SPLL presets are bit-identical.
  Found by one test 0.001 dB outside its tolerance, not re-pinned.
- Known fix, not done: the pump's waveform taken once (2e-8) costs ten
  times the step interpreted.  The exact pulse costs SSPLL runs 2.3x
  interpreted; a precomputed step would give that back.
- Two tests had compared the shortcut with itself.  8 mutations red.
- CI's 3.11 leg failed one new bound: it sat on a rounding floor that
  moves 100x with the numpy/scipy build.  Larger excitation, three stacks.
- Tests 2025 -> 2052.  Merged as #112.  -> `cairn/cross-domain.md` ("One
  filter step per period, loop by loop"), `tests/test_ref_rate_step.py`.

## 2026-12-24 · #107 (second half): `OscConfig.pn_table`, a curve as the oscillator

- A table of (offset, L dBc/Hz) replaces the Leeson triple in `analyze()`
  and `simulate()` on five loops; the ADPLL refuses it in three places.
  Without a table nothing moves, bit for bit.
- A table of a preset's own triple: +0.0064 dB on the oscillator's term at
  20 points/decade.  The issue's humped curve runs without a fit: 815.3 fs.
- The record carries the table's images (walk folded, floor held).  The
  first generator folded nothing; the MDLL found it (253.5 fs against
  280.8; now 280.9).
- Above its last point a table continues as fitted floor + walk, not as
  its end slope: a line through a knee read -9.0 dB/decade for -4.0.
- Decided without the owner's word, flagged in the PR: ADPLL refused; the
  Leeson boxes stay visible; the top continuation.
- Old, fixed here: the web workbench ended in a traceback on any form
  value the config refuses.  Old, not fixed: ILCM fine-record jitter ratio.
- 33 mutations red (one was green first: `np.allclose` atol on 1e-17).
- Tests 1962 -> 2025.  #107 has both halves now.
- -> `cairn/cross-domain.md` ("A tabulated oscillator"), `tests/test_pn_table.py`.
- Merged as #111 (main `2699caa`); the owner accepted all three decisions.

## 2026-12-24 · #107 (first half): `fit_leeson` takes a window and says what it left out

- `f_min` / `f_max`; the deviation is reported over everything given
  (in the window and outside it), with notes.  No window: old numbers
  exactly.
- Issue's table on `spll_100m_8g`, oscillator's share of the output, fit
  vs table: -1.98 dB fitted on everything, +6.84 dB below the hump (the
  fit with the best residual), -0.28 dB on the decade around where the
  oscillator reaches the output.
- New note "not a Leeson shape"; no false alarm at <= 0.5 dB scatter for
  12-800 points (400 seeds each).  Also said: a window with only 1/f^3.
- Finding, not fixed: the fit reads low by 1.5 sigma^2 nepers under
  scatter (-0.35 dB at 1 dB).  Older than this change.
- Three front ends: two boxes, the rows, the notes, the window shaded.
  The example they open with is a locked spectrum and now says so in
  Leeson mode.  20 mutations red; phone page broken by hand, red.
- Tests 1921 -> 1962.  The table (`pn_table`) is the other half, not begun.
- Pitfall: two new tests failed on the pinned floor only; build it with `uv`.
- Merged as #110 (main `f084b6f`); CI 1792 / 1775 / 1774 + 1 skipped / 170 + 3.
- -> `cairn/fit-notes.md` (last section), `tests/test_fit_window.py`.

## 2026-12-24 · #108: the gm pulse starts after the sample, in all three places

- `SamplerConfig.pulse_delay_s`; one start time `pulse_start_s()` for
  `analyze()`, the reference-rate engine and the oversampled one.  Before,
  a kickback of any size delayed the pulse in the oversampled run only.
- Owner: `kick_delay_s` keeps the engine's layout (kickback first, pulse
  that long after it), not the issue's proposal.  Form label corrected.
- Zero delay hash-identical on 8 presets x 3 readings, both kernel builds.
- SSPLL model exact against an image sum (5e-7); both engines' own loops
  read from transients agree with it (4e-5 SSPLL, 8e-4 SPLL).
- Found: the sampled SSPLL loses 0.61-0.87 of `2 pi f_ugb T0`, not all of
  it; a seam at zero delay on the reference-rate engine (`lf_pulse`'s
  impulse branch, 2e-4 to 8e-4); the SPLL's top band depends on the delay.
- Pitfall recorded: a pedestal made my first transient ratio read 10-17 %
  off.  `cairn/cross-domain.md` "The gm pulse starts after the sampling
  instant"; `tests/test_pulse_delay.py` (90 tests, 19 break-checks red).
- Merged as #109 (main `cb4033e`); CI 1751 / 1734 / 1733 + 1 skipped / 170 + 3.

## 2026-12-24 · v0.9.7: a release that only measures

- Owner: cut v0.9.7 so the libraries pinning a commit have a point to cite.
  No code; `src` is `9b80010`.  Notes written for someone comparing versions.
- The table is measured, not collected: v0.9.6 and the release commit side by
  side through one script, plus a lighter pass on each of the 23 commits that
  touch `src/pllsim`.  Four changes move every stock number (#90, #95, #99,
  #104); 14 of 18 linear headlines, 11 of 18 runs; ILCM / MDLL bit-identical.
- Found by measuring, in no PR text: fine-mode runs with noise on (1011 ->
  163 fs on the SSPLL), v0.9.6's ex03 / ex04 no longer lock (FLL bound), the
  selector's fractional recommendation, lock times, an ADPLL clock profile
  from before #104 integrating to 443 fs where the output has 117.
- Slip of ours corrected: #104's 105.78 fs is 105.77.
- `cairn/releasing.md` (new): what a release has to get right, and how the
  table was made.  `docs/release-notes/v0.9.7.md`.
- Merged as #106 (main `9f9c967`).  Checked after: tag `v0.9.7` (annotated)
  and the release both point at `9f9c967`; release body = the notes file.

## 2026-12-24 · polar_tx re-pinned to 59c3adf; told of `dco-dither-white`

- polar_tx#38 closed by their PR #39 (main `bc18640`): 23 vendored files at
  `59c3adf`, `adpll_rxband` reads `pn_breakdown` / `pn_sampled`, their
  response engine's noise reads `pn_sampled`.  Checked in their tree.
- Their independent bare-carrier table agrees with ours within 0.2 dB.
- Owner: tell them of the flag.  Comment on polar_tx#38; #105 applied to a
  scratch copy of `bc18640`: all six of their ADPLL presets fire the note
  (word 0.289 / 0.084 / 0.121 LSB), every number bit-identical, their
  tests 486 passed / 10 skipped both ways.
- Their ROADMAP B3 keeps the fix (predict the colour) as upstream's.
- `cairn/adpll-continuous-time.md`, "Downstream".

## 2026-12-23 · `dco-dither-white`: the limit is flagged (not fixed)

- Owner: register the boundary and give a note first.
- Flag = the DCO word moves under 0.3 LSB RMS (1 LSB with plain rounding),
  or the loop is bang-bang, and dco_quant is a fifth of the budget above
  fref/10.  Calibrated on the dither's error recorded from the kernel.
- `ADPLL.dco_word_rms_lsb()` predicts the engine's word within 4 %; not in
  bang-bang mode, where the flag goes by share alone.
- No stock preset fires.  Two sweep points: flagged and fine at 4x the DCO
  step, pinned at 3.23 dB at 16x.
- 32 mutations; the one that stayed green (the share window's lower edge)
  is equivalent, and a test now says why.  The note is checked on screen in
  all three front ends and the phone page (6 more mutations, all red).
- `cairn/adpll-continuous-time.md`, same section.

## 2026-12-23 · Re-vendor asked of polar_tx; `dco_quant`'s white dither is a limit

- Owner asked for the request: polar_tx#38, pin bc64cb2 -> 59c3adf, 13 of
  their 23 files.  Overlaid on a copy of their main first.
- `simulate()` bit for bit on six presets; three of their tests fail, all
  because `adpll_rxband` multiplies by the hold that `analyze()` now has.
  Their budget on the old pin and the new `pn_breakdown`: 0.02 dB apart.
- Found there, in this library: on their LTE-20 loop with no modulation
  the EFM1's error is not white (lag-1 0.49) and both readings sit
  1.4-3 dB high above 0.25 fref.  The measured colour closes it to
  0.2 dB.  The pre-#94 formula fitted by coincidence.  Open, not fixed.
- `cairn/adpll-continuous-time.md`, "`dco_quant` assumes a white dither".

## 2026-12-23 · ADPLL `analyze()` reports the output, not the record (issue #94)

- Owner: "continuous-time convention".  `pn_breakdown` / `jitter_fs` had
  been the z-domain transfers read at any offset: a copy of the plateau at
  every multiple of fref.  Stock jitter 118.09 -> 105.78 fs, bang-bang
  141.83 -> 107.72.  `simulate()` unchanged.
- Output = sequence x frequency hold (sinc^2, the kernel holds frequency);
  the DCO directly plus its folded images through the loop.  New
  `pn_sampled` is the record's reading; the comparator and the overlay use
  it for a reference-rate record, and the run says so in a note.
- Checked against a loop stepped inside the period: 0.14 dB over 16
  windows to 2 fref.  Stock record against `pn_sampled`: 0.3 dB.
- The image had been hiding the bang-bang gap: the model reads 13-14 %
  under its run.  Registered boundary, not fixed; tests now pin the ratio.
- Pitfall: `np.allclose(rtol=)` / `pytest.approx(rel=)` on PSDs pass
  anything.  7 of 37 mutations stayed green until that was removed.
- `cairn/adpll-continuous-time.md`; corrections in `cross-domain.md`.

## 2026-12-23 · The 3.10 floor leaves `fine_heavy` out too

- #102 (#98) merged, main a32ddd4, all four jobs green -- but the floor
  took 33:45 on the PR and 35:02 on main against a limit of 40 (17:51 on
  #101, same selection).  Uniformly slow runners, not a test.
- Owner chose deselecting over a longer limit.  `fine_heavy` now runs on
  the compiled leg only; `tests/test_ci_selection.py` pins the two jobs
  that leave it out and that exactly one still runs it.
- What ties the kernel paths is `test_kernels.py` (every preset, edge and
  fine x8, bit for bit): on both matrix legs, since both install numba;
  on the floor it is a determinism check.  Two drafts of the workflow
  comment had this wrong before the test was read.
- Unrun interpreted from now on: 24 lines of bridge and Qt page code.
- `cairn/compiled-kernels.md`, "Addition (2026-12-23, later)" + pitfall.

## 2026-12-23 · `fit_closed_loop` says what it did not find (issue #98)

- Owner: #98 after #97, its own small change.  No estimate moved; the
  residual and a new `ClosedLoopFit.notes` did.
- The residual was wrong on its own terms: the skirt as seen was *added*
  to the shaped plateau whose tail it already holds.  2.3-2.7 dB on
  spectra the fit read to 5 %, 4.7-17.6 on every preset.  Now the lower
  envelope of the two, from the plateau window up: 0.33-1.28 dB there.
- Four notes, thresholds calibrated on the template's own family: no
  roll-off, sloping plateau (3 dB/dec), damping at an end of 0.2..8,
  residual over 2 dB.
- The issue's own example fits to 0.31 dB -- an oscillator taking over
  before the corner *is* a heavily damped loop's spectrum.  Only the
  missing peak gives it away; the residual cannot.
- Silence is not a verdict (`cppll_frac`: no note, PM 85 read, 51 true).
- Qt showed neither the residual nor the budget notes; all three front
  ends now print the same lines.
- `cairn/fit-notes.md`; `tests/test_fit_notes.py`.

## 2026-12-23 · `test (3.11)` was timing out since #96; marker `fine_heavy`

- #100 (#97) merged on the owner's word, main 43228d5, with `test (3.11)`
  cancelled at its 45-min limit.  Same on main after #99, twice: the leg
  had been red since that merge.
- Cause: #96 made the fine record 1.47x dearer interpreted; the tests on
  that path are the leg's tail, and CI traces coverage on top.  An earlier
  note here said the leg had not got longer -- corrected in place.
- Owner chose: heavy tests on compiled kernels only.  Marker on 17 items;
  only the interpreted + coverage leg deselects it (3.12 and the 3.10
  floor run them).  `tests/test_ci_selection.py` pins the set and the job.
- Local, as CI runs it: 18:00 (was 25:12 without coverage), coverage
  92.92 % against a floor of 88.  The SPLL kernel's fine branch fell out of
  the count, so its test was unmarked again.
- `cairn/compiled-kernels.md`, "Correction (2026-12-23)" + pitfall.

## 2026-12-22 · Reference close-in slope `ref_pn_slope` (issue #97); ILCMWRAP registered

- Owner: #97 after #96, its own small change.
- `FlickerFloorPhase.slope` [dB/dec], default 10; `arch.base.
  reference_source(c)` replaces twelve hand-built call sites; the field is
  on all seven forms (279 audited fields).  Slope 10 is bit-identical to
  the commit before (18 presets, both domains, both kernel paths).
- Both domains carry it: analyze() exactly (ratio of sources, 1e-12);
  simulate() within 0.55 dB at 20 dB/dec and 0.8 dB at 30 on all seven
  loops, by differencing two runs of one seed.
- New run note: a steep reference and a record too short to reach the
  band's lower edge (sspll, 30 dB/dec: 247.9 model, 182.2 at 100k cycles,
  252.3 at 205k).  Flicker runs say nothing new.
- New finding ILCMWRAP: the ILCM wraps about the ideal grid, not the
  injection; a reference wandering past pi reads as 3038 slips, +12 dB.
  Fix known (two lines), not applied.  Findings 1 -> 2.
- 33 break-checks red, 0 survivors.
- `cairn/cross-domain.md` (last section + pitfall), `cairn/dial-audit.md`.

## 2026-12-22 · The oscillator integrates the control voltage (issue #96; closes SSREC, VHOLD, FINEDIV)

- Owner: #96 first, one change for all three.  Kernels advance phase on
  the period *mean* of vctrl; one frequency `fm` per period for loop,
  record, FLL count and `freq_out` (now a period mean).
  `LoopFilter.cm`, `lf_pulse` / `lf_drive_fine` return means.
- Models: SSPLL analyze + synthesis on `charge_mean_tf_z`; SPLL open loop
  times `pulse_response`.  sspll_19p2m 152.43 -> 167.52 fs, crossover 0.87
  -> 1.24 MHz (its model had held too).
- Eleven analog presets: run/model 0.900-1.039 -> 0.989-1.010, worst band
  2.06 -> 0.72 dB.  Six "CT" gaps were the hold: out of the register
  (12 -> 6); `ct-approx` allowance 5.5 -> 0 dB.
- FLL: the step through R2 is now seen in full; `fll_stability` gained the
  bound `Kvco i R2 < f_release`; four presets, the selector, three examples
  retuned under it (pull-in 1.7-1.9x slower).
- New finding FINEINTERP (fine record interpolates the oscillator between
  edges, sinc^2; 1-5 % on that share).  Findings 3 -> 1.
- Left, stated: record aliasing, CT loop near fref/4, RNM goldens' hold.
- `cairn/cross-domain.md` (last section), `dial-audit.md` (+ cache pitfall).

## 2026-12-22 · Filter resistors in both domains (closes LFNOISE, R3NOISE); three engine gaps registered

- Owner: fix both as one change; register what blocked verification.
- `LoopFilter.resistor_inputs / resistor_tf / resistor_phase`: exact EMF ->
  vctrl in analyze() on all three analog loops (R3 gets a path on SSPLL and
  SPLL), and the same EMFs integrated to open-loop VCO phase in simulate().
  Continuous source, own random stream, no kernel changed.
- Linear: CPPLL 258.30 -> 257.15 fs, SSPLL 152.39 -> 152.43, SPLL 207.61 ->
  207.65.  Runs: +0.2 .. +4.7 % on the eleven analog presets.
- Verified open loop (theory) and through the loop against the oscillator's
  own noise -- not as "run == model", which older defects block.
- New findings, open: SSREC (SSPLL record 3 dB low on VCO-phase noise; the
  model is right), VHOLD (held control voltage: 0.81 / 0.91 / 0.67 of the
  loop gain), FINEDIV (fine-record jitter with noise on).  Findings 2 -> 3.
- Benchmark table re-run; two rows had been stale before this (Gao, Elshazly).
- `cairn/cross-domain.md` (two new sections), `cairn/dial-audit.md` (entry +
  pitfall).

## 2026-12-22 · Preset names: the two ADPLLs say 10p05g; old names are aliases (closes INV)

- Owner's decision: rename, keep the old names working.
  `adpll_100m_10g` -> `adpll_100m_10p05g`, `adpll_bb_100m_10g` ->
  `adpll_bb_100m_10p05g` (both are 10.0503 GHz, FCW 100.503).
- `presets.PRESET_ALIASES`; an old name is accepted by `ALL_PRESETS`, a
  config file's "preset", the CLI, the bridge and `presets.<old>()`, and
  is listed nowhere.  Files, CLI output and export directories carry the
  current name.
- No number moves: 192/192 fingerprints, 438/438 exported files.
- Audit findings 3 -> 2 (LFNOISE, R3NOISE; both await the owner).
- Not renamed: release notes, older LOG entries, the ex05 file name.
- `cairn/dial-audit.md` (entry + pitfall: a name is checked in more places
  than it is looked up).

## 2026-12-22 · Dial audit, fix PR F: what a form shows (INERT, INV's reference-page half)

- Each architecture's config declares the fields its engine can never use
  (`unused_fields()`): ILCM `osc.gain`, the TDC loop's two BBPD fields, the
  band bank on ADPLL / ILCM / MDLL.  11 boxes gone from the three forms,
  the config file and the reference page (283 -> 272 form fields).
- A config file written before still loads, bit-identical (real 0.9.6
  files from main, also pasted into the phone page); a hand-typed edit of
  one is refused with the architecture's reason.
- `osc.n_bands` went with the step: left alone, 2 bands typed into the form
  was refused for a `band_step_hz` the form no longer showed.
- Corner report: an axis that scales only an unread field says so (kvco on
  the ILCM -- the config moved, no figure could).
- Reference page: "Not on the form" per architecture, generated; the
  `lock_detect` heading that never rendered is gone.
- 192/192 stock fingerprints, 438/438 exported files identical.  Open:
  the two ADPLL preset names (10.0503 GHz under "10g"), LFNOISE, R3NOISE.
- `cairn/dial-audit.md` (PR F entry, a correction to PR E's count, pitfall).

## 2026-12-21 · Dial audit, fix PR E: what the corner axes reach (TEMP, CORNERF0, VDD)

- TEMP: one temperature per analog loop (`cp.temp_k` new, `sampler.temp_k`)
  reaching pump/gm noise, kT/C and the filter resistors in analyze().  The
  sampling loops' kT/C and resistor never read it: SPLL at 4x T was
  246 fs linear against 370 fs in the run, now 395.  The axis is a ratio
  from nominal (it stepped 0.15 dB between 27.00 and 27.01 C).
- CORNERF0: ILCM/MDLL analyze() read `osc.f0 - fout + f_free_error` and
  what the tracking loop leaves of it; `f_free_error` now means in
  analyze() what it means in simulate().  An FTL detector offset is a
  spur: 1 ps gives -42.9 dBc, the run -41.9.
- VDD: kept; the report says what the supply did, and lists under the
  table what each corner made analyze() say.
- No stock analyze()/simulate() figure moves (177/192 fingerprints; the 15
  are corner rows).  Found, open: LFNOISE (no engine draws filter-resistor
  noise: 50.9 fs linear, 0.0005 fs in the run), R3NOISE (SSPLL/SPLL have
  no R3 term).  35 reversions red.
- `cairn/cross-domain.md` (two new sections), `cairn/dial-audit.md`.

## 2026-12-12 · DTC gain error: one rule for analyze() and simulate()

- `frac.dtc.gain_error_residual` is what the DTC keeps when no gain LMS
  adapts; with one adapting both domains take it as removed
  (`arch.base.dtc_gain_error`).  Before: analyze() always, simulate() never.
- No stock simulate() figure moves; the linear headline of the seven DTC
  presets does (sspll_frac 287.9 -> 155.6 fs, simulate 137.4).
- Five pinned "dsm-tonal" gaps were this mismatch and close (6.84 -> 1.29).
  Tonal-against-white is real only for an uncorrected error: 6.72 dB,
  pinned at a new LMS-off point.  Correction appended; the Markulic "reads
  as the published worst channel" was the same coincidence.
- Spur pages (web, Qt, Android) run without the LMS, through one recipe.
- Found, open: simulate() is not repeatable on one object (calibrator state
  stays in the config; adpll_bb 140 -> 132 -> 121 fs).  It had made the
  sensitivity gate vacuous on the DTC presets -- gate fixed, behaviour left
  to the owner.  Also open: BB-ADPLL spur table; a 4/13 channel 6.8 dB high.
- 25 reversions red.  `cairn/cross-domain.md`, `cairn/dial-audit.md`.

## 2026-12-12 · Dial audit, fix PR D: tuning-law non-linearity and the doubler reach analyze()

- NL: SSPLL/SPLL analyze() used the nominal Kvco; now the slope at the
  operating point (`arch.base.operating_kvco`, the CPPLL's lines moved).
  spll nl1 0.5: 267.08 fs against simulate's 251.15 (0.940; stock 0.945).
- The finding's "never reached fout" was not instability: both engines
  started at the linear voltage estimate.  They start at `v_for(fout)` now;
  an even band bank started 20 MHz off for the same reason.
- DBL: CPPLL analyze() has the fref/2 line of a doubler duty error (sampled
  loop, all images summed) and the pump's longer on-time.  Three loops,
  1e-4..2e-2: within 0.07 dB of `simulate(fine_oversample=32)`.
- `find_spurs` read the fs/2 bin 3 dB high (two sidebands in one bin), and
  a reference-rate record folds every odd multiple into it: fixed, noted.
- Fractional-N with a doubler is not modelled (residue folds in band:
  166.6 -> 463.5 fs at 0.5 %); boundary `doubler-fracn`, pinned 8.45 dB.
- 192/192 stock fingerprints identical.  18 reversions red.  5 findings left.
- `cairn/cross-domain.md` (two new sections), `cairn/dial-audit.md`.

## 2026-12-12 · The exported RNM tops are compiled and run; nine defects behind that

- Owner's call after PR C: fix the export tops before PR D.
- `tests/test_export_rnm_cosim.py` compiles each top with the testbench it
  ships (iverilog, `wreal` rewritten as `wire real`) and compares every
  golden column on every cycle: 18 presets, 30 variants, all 261 dial rows.
  24 s.  Before the fixes: 4 of 18 presets passed.
- Fixed: `frac_word` undeclared (7 presets did not elaborate); loop-filter
  `B` applied through `Ad` twice (every analog top); TDC code rounded where
  the golden truncates; DTC code rounded twice; ties (`py_round`); DTC INL
  sine hard-coded to zero in three tops and the polynomial in none; no band
  offset or rails in the analog tops; goldens evaluated the law in band 0.
- The eleven analog failures I had put down as "maybe my harness" were the
  loop filter.  The two I then blamed on the blocks *were* my harness (it
  read `//` comments).
- 17 reversions of the fixes each red.  Library untouched (192/192); no
  stock golden table changes; 16 of 20 tops change text.
- Current truth, the pitfalls and what stays unverified (`ams/`, every
  EN_NOISE branch): `cairn/export.md`.

## 2026-12-11 · Dial audit, fix PR C: the bang-bang filter's IIR stages reach simulate()

- `adpll_bbpd_kernel` runs `dlf.iir_lambdas` after the PI sum, as the TDC
  kernel and `_dlf_fr()` do.  (0.02,): simulate 140.69 -> 281.83 fs against
  analyze's 251.97; the peak is there (639 kHz, +11.7 dB; model 762 kHz).
- Same change in export's golden engine and RNM top -- they had no IIR
  either.  Golden and kernel agree on every cycle (20k, four settings).
- No stage = the old arithmetic: 192/192 stock fingerprints and 438/438
  exported files bit-identical.  8 mutations red.  7 findings left.
- The sweep could not have seen this: a 0.1 stage the engine ignores reads
  5.44 dB against a 6.00 limit.  One grid point added, and it says so.
- Seen on the way, not fixed: compiling the RNM tops with iverilog, 7 of 18
  do not elaborate (`frac_word` undeclared), the TDC top rounds where its
  golden truncates, and the CPPLL/SSPLL/SPLL tops differ from their tables
  at cycle 0 (cause not looked for).  `cairn/export.md`.
- Low margin, IIR or not: the model's peak sits 19-42 % above the simulated
  one.  `cairn/cross-domain.md`, "Bang-bang loop at low margin".

## 2026-12-11 · PR B corrected: the gain-error spur series stopped at 16 harmonics

- Found before filing the re-vendor request on polar_tx, by overlaying the
  change on their copy and measuring their loops (overlay itself: no
  conflict, 72/72 of their ADPLL fingerprints bit-identical).
- LTE-20 loop: the 23rd harmonic is the second-strongest line and was not in
  the table; noise + lines 423.6 fs against 489.7 simulated.  Now 1024
  harmonics with a gain error (INL alone bit-identical), 16 listed, jitter
  summed over all: 495.3.  192/192 fingerprints unchanged, 5 mutations red.
- Two things seen there and left open: weak high harmonics over-predicted by
  2-8 dB on that loop; and a 2/13 channel with a 20 ps TDC where simulate()
  moves 837-2074 fs with bin placement and analyze() does not.
- Details and the lesson (three fractions on one loop was one case):
  `cairn/cross-domain.md`, "TDC gain error".

## 2026-12-10 · Dial audit, fix PR B: analyze() reads `tdc.gain_error`

- Fractional channel: sawtooth spur family through the detector's slope
  (stock +0.05: -32.3 dBc at 600 kHz in both domains; six strongest lines
  within 0.4 dB for |ge| <= 0.1) and a wrap-noise term at unit gain
  (`tdc_gain_wrap`; total within 0.8 dB between the lines).
- `jitter_fs` stays noise-only: 124.6 fs + 589.6 fs of lines = 602.6 against
  simulate's 601.7.  The note quotes the lines' fs.
- Beyond +-0.1 and on integer channels the model says so (note, boundary
  `tdc-gain-error`, two pinned gaps).  Mistake on the way: scaling the loop
  gain for noise too.
- 180/180 stock fingerprints bit-identical; 11 mutations each went red.
  ex05 compares its calibrated run with a calibrated model.  8 findings left.
- Open, seen here: `compare_domains` raises no flag for `tdc.inl_sin` lines
  in band (+8.6 dB).  Details: `cairn/cross-domain.md`, "TDC gain error".

## 2026-12-06 · Dial audit, fix PR A: six findings closed, no stock number moves

- Owner's decisions: merge the audit (#83) first; refuse unusable options;
  keep the corner vdd axis with a note; unify gain_error_residual; hide
  inapplicable fields with config-file compatibility.
- Closed: DIV0, GATE, OPTS, MDLLNL, RAIL, FREERR, and INV items 3-4.  The
  repaired field-sensitivity gate flagged ILCM `osc.gain` on its first run.
- 180/180 stock fingerprints bit-identical to main; nine mutations of the
  fixes each went red.  Nine findings remain (PRs B-F).
- Correction in the same PR: the ILCM's refusal of `osc.pushing_hz_v` was
  false (its kernel applies pushing), so the ILCM now accepts it.  Then all
  19 refusals were checked past validation; none other is wrong, one
  message was (ADPLL bands), and a test now checks every refusal's claim.
- Order, scope of each PR and what polar_tx must re-vendor:
  `cairn/dial-audit.md`.

## 2026-12-05 · One-notch dial audit: 282 fields, 15 findings, nothing fixed

- Every form field of the seven reference presets now declares where one
  notch reads (analyze / simulate) and under what condition;
  `tests/test_field_dial.py` checks both sides.  Also dialled: simulate()
  options, corner axes, selector, lock detector, preset table, config keys.
- 15 findings recorded in `docs/roadmap.md` (generated from the same
  table), each with evidence, a repro command, impact and which downstream
  repo carries the file.  Largest: BBPD `dlf.iir_lambdas` is analyze-only,
  `tdc.gain_error` simulate-only (118 vs 602 fs), SSPLL/SPLL analyze ignore
  `osc.nl1/nl2`, postprocess divides by zero on an exact noise-free settle.
- The older field-sensitivity gate has never examined the ILCM or MDLL
  (NaN phase margin makes every field "move").
- No file under `src/` changed.  Method and pitfalls: `cairn/dial-audit.md`.

## 2026-11-18 · Issue #80 part 2: subtractive TDC dither

- `TDCConfig.dither_lsb` / `dither_gain_error`, TDC mode only (dtc_bbpd
  refuses them); `analyze()` gains `tdc_dither_gain`, and
  `ADPLL.tdc_dither_mod_residual(f, dev_rms)` covers modulation.
- 1 LSB makes #80's ramp error random; integer-N CW needs 2-3 LSB because
  the DCO-edge bin is short.  Notes count the dither's RMS rather than
  trusting an integer width -- a deviation from what fmcw_radar asked,
  driven by the +2.9 dB it would have hidden.
- Corrected my own estimate on #80: the modulation residual is -19.5 dB
  under tdc_quant for their loop, not -34.  Details and every number:
  `cairn/cross-domain.md`.

## 2026-11-18 · Issue #80 part 1: a ramp sweeps the TDC, it does not dither it

- fmcw_radar's 12.2 ps TDC on a +-500 MHz sawtooth: PSD level agrees with
  analyze(); the part common to every ramp is 3-8 dB under the total at
  0.09 bin (random: -12 dB over 16 ramps) and makes radar ghost targets.
- Corrected the three places that said a ramp dithers the TDC; added a
  simulate() note (`tdc_modulation_repeats`, < 0.5 bin with mod_freq).
- Fixed on the way: the lock check left mod_freq in freq_out, so every
  sawtooth chirp read "never reached fout".  ADPLL and SSPLL.
- Part 2 (subtractive TDC dither, `TDCConfig.dither_lsb` /
  `dither_gain_error`) is proposed on #80, waiting for their reply.
  Numbers and reasoning: `cairn/cross-domain.md`.

## 2026-11-12 · Licence as an SPDX string; #76 and halo_serdes#149 closed

- `pyproject`: `license = "MIT"` + `license-files`, setuptools floor 68 ->
  77 (76 rejects the string form; measured).  Removes the deprecation that
  becomes a build failure on 2027-02-18.  Wheel package files identical
  by sha256, sdist file list identical (183), metadata gains
  `License-Expression: MIT`.
- fmcw_radar closed #76 after re-running its loop on `5564c64`; numbers in
  `cairn/cross-domain.md`.  halo_serdes#150 merged, #149 closed; correction
  in `cairn/clock-profile.md`.

## 2026-11-12 · TDC jitter wraps at the range edge instead of being clipped

- Decided the open item from #77: TDC jitter is input-referred, so the
  kernel now applies it to the sampling instant like reference jitter, and
  a sample pushed across a DCO edge wraps.  It used to be clamped at 0, at
  exactly the integer-N lock point.
- Jitter dominant: integer -5.33 -> +0.33..+0.68 dB, fraction 0.5 -2.74 ->
  +0.32..+0.70, fraction 0.37 unchanged at +0.35..+0.71.  The dead-zone
  table is now monotone and the 0.5-bin threshold fits it better.
- No preset sets TDC jitter, so no stock number moves; same draw order, so
  interpreted and compiled kernels stay bit-identical.

## 2026-11-12 · TDC ADPLL: tdc_jitter term and the integer-N dead zone (issue #76)

- fmcw_radar's two findings reproduced to the decibel.  `analyze()` gains
  `tdc_jitter` (sampled white, tdc_quant's path and convention); with the
  jitter dominant on a fractional FCW the domains agree within 0.6 dB.
- New boundary `tdc-dead-zone`: integer-N with < 0.5 bin of dither.  The
  dither threshold is conservative: stock-at-integer-N (0.20 bin) is flagged
  and agrees; 4x coarser TDC is pinned at 13.91 dB.  Data and the reason a
  single threshold cannot predict the size: `cairn/cross-domain.md`.
- Found while checking the term, and left open: simulate() clips TDC jitter
  at the integer-N lock point (TDC parked at its range edge).
- No stock number moves: every ADPLL preset's analyze() is identical to main.

## 2026-11-11 · halo_serdes#149 answered: both accepted in their PR #150, verified with real files

- They fixed the `f0_hz` override's documented use and adopted the four
  multiplier keys as validated metadata.  Our 60 real files (N 2..32) load
  through #150's reader with every field equal; f_in*N == f0 exactly.
- Asymmetry noted, not fixed: our reader refuses their `save` output.
  Details: `cairn/clock-profile.md`.

## 2026-11-11 · Halo_Serdes consumer side read; two requests raised (halo_serdes#149)

- My "unverified 3 dB spur amplitude" worry was only in their plan document:
  their code uses the peak.  Correction recorded in `cairn/clock-profile.md`.
- Raised instead: their `f0_hz` override is documented for multiplied and
  divided clocks and is wrong by N there (Wu'19 x10: 8.09 fs against 80.85);
  and their loader rejects #72's four multiplier keys.  The format is
  theirs; both are their decision.  Vendored colored/jitter: no drift.

## 2026-11-11 · Profile header says "single-sideband" in words; topology A declined

- mmw60_trx lost a factor 2 converting `ipn_dbc` to variance.  The profile
  header now states SSB, S_phi = 2*10^(L/10), integrated SSB dBc =
  10*log10(variance/2), and spur dbc = one PM sideband (peak 2*10^(dbc/20));
  tests check each against the library.  Only `#` lines change.
- Topology A wants 54 GHz from an 18 GHz (x3) or 13.5 GHz (x4) PLL.  Stated
  coverage ends at 12 GHz and the highest anchor is 10.25 GHz, so no file is
  made rather than extrapolate a VCO.  54 GHz / 52 MHz = 13500/13: the same
  4 MHz tone as topology B for x3, x4 and x9.
- Halo_Serdes' plan gives spur sine amplitude as the RMS phase (3 dB low);
  noted in `cairn/clock-profile.md`, unverified in their code.

## 2026-11-11 · Clock profile after an integer ×N multiplier (issue #71)

- mmw60_trx needs its 60.48 GHz LO as a profile file.  Added `multiply_by`,
  `floor_dbchz` and `spur_rejection_db` to `write_clock_profile`, matching CLI
  flags, 27 tests, and the N = 10 file in ex22.  Contract and measurements:
  `cairn/clock-profile.md`, "After an integer multiplier".
- The issue's 60.48/6.253 = 9.672 is not a realisable N.  The ×10 file
  retunes Wu'19 to 6.048 GHz and recentres its VCO, which otherwise trips
  `tuning-swing`.
- Floor and rejection have no defaults, because nothing here measures them.
  ex22's values are labelled placeholders in the file itself.
- Unmultiplied files are byte-identical to before (8 presets diffed).
- Twelve mutations each turn a test red; one first "passed" only because its
  search string matched nothing, and was redone.
- Two corrections to my first issue reply, recorded in the topic note: the
  floor/LO-level mix-up, and one leakage spur entry rather than two.
- CI went red on mypy 2.4.1 (unpinned): it types `st.columns(n)` by length,
  and two web pages reused one name for rows of different widths.  Renamed.

## 2026-10-03 · upload-artifact 4→7 and setup-java 5→6, verified by real builds

- #69 and #68 merged (`b2aed7e`, `67ec655`).  Both touch only
  dispatch-only workflows, so their green PR CI never ran either action;
  verification was three builds dispatched on `67ec655`: Android #24,
  windows-exe #12 (both), windows-exe-nuitka #11 (qt).  All green.
- Release notes read first: Node 24 (runner >= 2.327.1), ESM, v7's
  `archive` input defaulting to the old zipped upload, setup-java dropping
  `adopt*` and adding checksum/signature checks.  None touches the inputs
  used here.
- Measured: APKs 84,334,996 / 88,337,380 B; qt 107,598,846, web
  121,801,151, qt-nuitka 69,158,789 B; all within 0.07 % of the previous
  success.  `apk_check`: interpreted 34 source / 0 native, compiled 0 / 68.
  No "Node.js 20" line in any log, so the last Node 20 action is gone.
- Still unexercised: setup-java resolved Temurin 17.0.20+1 from the tool
  cache, and a cache hit is not re-verified, so the new checks never ran.
  `actions/cache@v6` has now saved (nuitka-qt key) but not yet restored.

## 2026-10-01 · Clock phase-noise profile export: the seam to Halo_Serdes

- New `export/clock_profile.py`, `pllsim export --clock-profile`, ex22 and 60
  tests: the linear model's total L(f) on a log-uniform 100 Hz..f0/2 grid
  plus the spur table as the YAML file Halo_Serdes reads; the seven JSSC
  anchors of ex14 are the seven files it ships.  Contract, decisions and
  measurements: `cairn/clock-profile.md`.
- The decision worth remembering: the exporter refuses a grid that stops
  short of f0/2 instead of holding the tail flat -- measured on the Dartizio
  ADPLL the flat tail integrates to 747 fs against the model's own 179 fs,
  because the default grid ends on a lobe at 2 fref.  The CLI and ex22
  analyse on `profile_grid(f0)`, so the file is the model point for point
  and integrates back to `ar.jitter_fs` to round-off.
- Two findings for the consumer side, not defects here: the whole-profile
  jitter of the sampled-loop clocks is far above the in-band figure (ILCM
  639 vs 83 fs) and a 60/decade log grid resolves their lobes above fref
  only roughly (ADPLL 179 / 160 / 176 fs at 60 / 200 / 600 per decade).
- Environment trap, again: a fresh container has no iverilog and no tags, and
  with PLLSIM_CI=1 that reads as 4 failed + 4 errors in test_export_rtl and
  test_docs_consistency; `apt-get install iverilog` + `git fetch --tags`.

## 2026-09-11 · v0.9.6 cut: the MDLL record fix ships

- `pyproject` to 0.9.6 with `docs/release-notes/v0.9.6.md` in the same
  commit.  One change above v0.9.5, the field-reported MDLL mismatch and the
  gate/product divergence behind it; the entry below has the measurements.
- No stock figure moves, same reason as last time and re-checked: `jitter_fs`
  integrates the periodogram exactly as before.  Counts 962 -> 967, main 892,
  sweep 75.
- Local trap worth remembering: `test_an_untagged_release_says_why_in_its_own
  _notes` went red on v0.9.5.md until `git fetch --tags`.  This container's
  clone had no tags, so the test could not tell "released" from "never
  tagged".  Not a defect -- CI checks out with `fetch-depth: 0` -- but the
  failure reads like a real one, so check the local tag list first.

## 2026-09-11 · MDLL's two views disagreed because the gate read a different record

- Field report from the APK and the Windows exe: the MDLL's frequency- and
  time-domain views do not agree.  They did not, by 8-11 dB, and the sweep
  was green throughout because it compared the oversampled record while
  every front end drew the reference-edge one.  `plot_pn_breakdown` took
  `sim.f_psd` for all six architectures; the sweep grid named
  `psd_source="fine"` for the MDLL by hand with no comment.  Details and
  the per-band numbers: `cairn/cross-domain.md`, Pitfalls.
- Fixed at the single point that can no longer disagree:
  `SimResult.reported_psd` returns the record `jitter_fs` was integrated
  from, and both the plot and `compare_domains` defer to it.  All three
  surfaces go through that one plotting call, checked by search rather than
  assumed.
- Second finding, which nearly became a fake gap: routing the comparator to
  the fine record put `ilcm-fref-x2.0` at 2.37 dB over a 2.0 base with no
  flag.  Seeds 1-5 read +2.37, +1.56, +1.22, -0.50, +1.97 in that band -- a
  raw periodogram's variance, not physics.  `attach_fine` now keeps a Welch
  estimate of the same trace for comparison and display and the periodogram
  for the spur table; the worst-band spread over those seeds fell 2.87 ->
  0.73 dB.
- Measured after: sweep 56 passed with every pinned gap unmoved, and no
  documented figure changes -- `jitter_fs` still comes from the periodogram
  (MDLL 345.4/281.2 fs, ILCM 113.3/114.5, CPPLL 258.3/236.0 as before).

## 2026-09-11 · v0.9.5 cut: the six loops ship compiled

- `pyproject` to 0.9.5 with `docs/release-notes/v0.9.5.md` in the same
  commit, because the notes *cause* the release and cannot be backfilled.
  Six commits had accumulated above v0.9.4 including the P4 kernels -- the
  same shape as the v0.9.1 tag that was lost, which is why this was the
  first thing cleared.
- No stock figure moves, and that is measured rather than hoped: no preset
  sets `bb_meta_window_s` (default 0.0), so the one deliberate realization
  change cannot reach anything shipped; the golden comparison had already
  put ILCM, MDLL and both ADPLL modes bit-identical and the analog loops at
  1e-16..1e-9 relative.  Counts measured at 962 total, 887 main, 75 sweep --
  README and index.html already said 962.
- Generated artefacts regenerated rather than hand-edited: roadmap,
  config-reference, facts.json and the deck.  `pllsim.__version__` reads
  installed metadata, so `pip install -e . --no-deps` is needed before the
  generators see a new version -- the first roadmap run still said v0.9.4.
- Pre-existing drift fixed on the way past: `docs/reports/README.md` named
  the v0.9.3 deck while v0.9.4 was the shipped one.
- Both doc gates were broken on purpose to confirm they are live: hiding
  the notes file fails `test_the_version_being_shipped_has_notes`, and a
  wrong count in facts.json fails `test_the_shipped_deck_matches_those_facts`.

## 2026-09-10 · Correction: the repository is public, and main was not the default branch

- Two premises this log has leaned on turn out to be wrong as of today's
  measurement.  **The repository is public** (`private: false` from the
  repository API), so Actions minutes are not metered; the entries below
  dated 2026-08 that reason from "private-repo minutes" stay as written,
  because they record what was believed then and I cannot date the
  visibility change.  The live statements that gave that reason -- in
  `ci.yml`, `android.yml`, `.cairn/config.yaml` and the android-build
  skill -- are corrected in place.  Every decision they justified stands;
  the surviving cost is wall clock and runner contention, not money
  (measured: a full queue delayed one job by 17 minutes today).
- **The default branch was `claude/pll-system-simulation-model-vbi9s9`, not
  `main`**, until it was changed today.  That explains three things this
  log had recorded as unexplained or mis-attributed: Dependabot opened its
  PRs against a working branch that gets reset onto main, so merging them
  there would have discarded them; resetting that branch rewrote the
  repository's default branch; and each reset made Dependabot recreate
  every open PR, which is what produced the ten runs in 25 seconds noted
  in the entry below.  I had written there that I could not determine what
  issued the `recreate` -- it was my own branch resets.
- Note for readers: cairn/ is committed and the repository is public, so
  these notes are published.

## 2026-09-10 · Every branch push was running CI twice

- `ci.yml` answers to both `push` and `pull_request`, and those two see
  different refs for the same commit (`refs/heads/<branch>` against
  `refs/pull/<n>/merge`).  The concurrency group was `ci-${{ github.ref }}`,
  so the two runs landed in different groups and neither cancelled the
  other.  Found by counting: five Dependabot PRs recreated at once produced
  ten runs in 25 seconds (runs 329-338), one `push` and one `pull_request`
  each, at ~57 runner-minutes per full run.
- Fixed by keying on the branch name, `ci-${{ github.head_ref ||
  github.ref_name }}` -- `head_ref` exists only on `pull_request`,
  `ref_name` only on `push`, so the fallback yields one string for both.
  The obvious `github.event.pull_request.number` does **not** work: that
  context is absent on `push`, so the push run falls back to the ref and
  the groups stay apart.  I proposed that version first and it was wrong.
- Measured on the fix itself: run 342 (`push`, 02bddbe) was cancelled 19 s
  in, when run 343 (`pull_request`, same sha) entered the group.
- Still duplicated, not addressed: resetting the branch onto main after a
  merge re-runs the whole suite on a tree main just ran (run 341 against
  run 340).

## 2026-09-10 · P4 on main, and what the split matrix costs the 3.11 leg

- PR #60 squash-merged as `7202a55`; auto-release did nothing, as intended
  (v0.9.4 is already tagged on `ad2db99` and this batch adds no notes -- the
  job printed only `v0.9.1: marked no-tag, skipping`).  Main's run 325 read
  887 passed on 3.11 and on 3.12, 886 passed + 1 skipped on the 3.10 floor,
  coverage 92.38 % against the 88 % floor, all 21 examples green.
- Measured, and the reason this entry exists: the 3.11 leg is now the
  *interpreted* one **and** on main it runs every example, a combination
  that did not exist when `timeout-minutes: 45` was chosen.  It took 31:39
  in pytest and 35:00 for the whole job -- 10 minutes of headroom, and the
  same step took 26:10 on the branch, so runner variance alone is worth
  ~5 minutes of it.  Nothing failed; raise the budget or move the
  every-example step to the compiled leg before assuming it will hold.

## 2026-09-10 · A streamlit AppTest flake on the 3.10 leg (open, not diagnosed)

- `tests/test_gui_compute.py::test_modulation_runs_and_reports_evm` failed
  once on `test-minimum` with `KeyError: 'client_state'` -- a key inside
  streamlit's own AppTest, not in this library.  Evidence, all on the same
  commit (6b58413): attempt 1 read `1 failed, 885 passed, 1 skipped`,
  attempt 2 read `886 passed, 1 skipped`; the same test passed on 3.11 and
  3.12 in that run; the commit touched only `loopfilter.cmag` and the
  packaging script, neither of which can reach a streamlit session.
- Recorded rather than fixed: the cause is not established, and a change
  made to something that reproduces once in ten runs is a guess.  Six
  repetitions on the exact floor stack (3.10.20, streamlit 1.63.0, numpy
  1.24.4) came back 24 of 24 clean each time with zero `client_state`
  occurrences -- but *serially*, because that venv has no xdist.  CI runs
  the leg under `-n 4`, so parallelism is the one variable left untested
  and the first place to look if it recurs; after that, AppTest state
  leaking between the pages one worker runs in sequence (`_run()` giving a
  fresh script context).

## 2026-09-10 · The mypy gate wants numba and mypy 2.x together

- CI's mypy (2.3.1, with numba's stubs installed by the new `[fast]` extra)
  rejected `core/jit.py`'s `from numba import njit as _x` / `_x = None`
  fallback; the container's 1.19 and the numba-less `venv_ci` both passed
  it.  `_load_njit()` returns instead of rebinding, and the pattern was
  confirmed red-then-green in a venv built with mypy 2.3.1 + numba.
- Pitfall recorded in `cairn/compiled-kernels.md`: the gate is one venv with
  *both*, not whichever mypy is on PATH.

## 2026-09-10 · Tolerance provenance, batches 1-4 (plan item 25)

- ~60 of the bare tolerance bounds in `tests/` now say where the number came
  from: the measured value with seed and run length, or the statistic it is
  a multiple of.  Covered: conventions, digital impairments, block units,
  core units, phase units, the five architecture files, and the synthesis,
  colored-noise, settling, modulation and drift files.
- Convention written down in CONTRIBUTING ("A tolerance says where it came
  from"): algebra / measurement / statistic, and say what you measured when
  you widen one.
- Two findings worth keeping: the ILCM's FTL residual sits at exactly -4 LSB
  against a 5 LSB bound (a bang-bang loop cannot beat its own LSB, so that
  bound has one LSB of margin by design, not by luck), and the SSPLL's
  false-lock test lands on -1.0000 fref to four decimals.
- Third finding: `design_sspll_filter` is the one synthesis call that uses
  most of its window (-1.7 % UGB, -2.2 deg PM against 6 % / 3.5 deg), because
  it targets the exact sampled model at UGB/fref = 1/19; the CP and DLF
  designs land inside 0.13 % and exactly.  Tightening that one would be false
  precision, and the comment now says so.
- The remaining bare sites are mostly GUI smoke bounds ("did it produce a
  plausible number") and `abs=1e-9` identities; the cross-domain `worst_db`
  ones only looked bare to a line scanner -- their provenance is in the
  enclosing docstring.

## 2026-09-10 · P4: the six loops are kernels, compiled by numba when it is there

- Every engine loop and every block's per-cycle arithmetic is a plain
  function under `core.jit.kernel`; `pip install -e .[fast]` compiles them,
  otherwise the same function interprets.  Measured 12-40x on the
  once-per-edge loops, ~50x oversampled, 4-7x where the FFT dominates.
  Decision (numba over the plan's Cython), the old-vs-new goldens (ILCM /
  MDLL / ADPLL bit-identical; the analog loops at 1e-9 because BLAS left the
  loop filter), the BBPD coin-flip realization change and every pitfall are
  in `cairn/compiled-kernels.md`.
- Gate: `tests/test_kernels.py` runs all 18 presets both ways in
  subprocesses and requires bit-identity.  It went red twice before it went
  green: numba's `np.exp`/`**`, then numpy-scalar complex division in the
  interpreted path (one bit, once in 3000 cycles), found by logging and
  replaying every filter update.  Both are rules in `core/jit.py` now.
- Pitfall: the container's mypy passed while the CI stack's (numpy 2.4.6
  stubs) flagged `fine = None` on an ndarray-typed local; `venv_ci` is the
  gate to run, not the system mypy.

## 2026-09-10 · v0.9.4 released; the hand-typed test count was 14 short

- PR #59 squash-merged (ad2db99); auto-release tagged v0.9.4 on that
  commit and published the notes within 21 s of the push.  CI on main:
  883 passed on 3.10 / 3.11 / 3.12, sweep 75 passed, every example ran.
- The notes, README and index.html said 944 tests / 869 in the main job:
  P3's numbers copied forward before the hygiene pass added 14.
  `facts.json` (measured) said 958 all along; the prose count test allows
  ±15 %, so nothing went red.  Fixed to 958 / 883 with a correction note
  in the release notes; the GitHub release body keeps the original text.
  Pitfall: refresh the count *after* the last test file lands, not when
  the notes are first drafted.

## 2026-09-09 · v0.9.4 cut

- `pyproject` 0.9.4 + `docs/release-notes/v0.9.4.md` in one commit, as the
  rule requires; index.html §11.24, roadmap and deck regenerated against
  the version.  Merging the PR is the release (auto-release walks the notes
  directory on push to main).

## 2026-09-09 · Code hygiene (plan item 22), and the Windows workflow proven

- One source each: `arch/base.dtc_t_target_of` (was five copies of the
  per-architecture residue→DTC-target mapping: two engines' analyze(),
  bridge, web, Qt); `guiutil.modulation_run/_axes` and `drift_run/_axes`
  (the GMSK/EVM and gain-ramp experiments, eight bare `+4000`s →
  `MOD_SKIP_CYCLES`).  `frac_spur_offsets` lives in `core/dtcspurs.py`
  (a modulator property, not the charge-pump loop's).
- `__all__` names `validation` and `cli`; `tests/test_package.py` pins
  both directions.  mypy `check_untyped_defs = true` (11 real errors
  fixed: an Optional indexed, kwargs an engine does not take).  ruff adds
  B/UP/SIM and covers `docs/`; every `zip()` says strict= on purpose.
  Provenance comments on the ADPLL and bridge tolerances the health check
  named.
- `windows-exe` dispatched from main after the reusable-workflow rewrite:
  green in 3.5 min through `windows-exe-build.yml`, artifact produced.
  P1-B2 closed.
- Pitfall: the local mypy gate passed and CI's failed with 19 errors —
  CI resolves the newest numpy (2.4: no `trapz` in the stubs) and PySide6
  stubs, the container had older ones.  Reproduced in a fresh venv
  (`uv venv` + latest wheels) and fixed for real: three Qt pages had
  named their result hook `render`, shadowing `QWidget.render` with a
  foreign signature (now `show_result`); eight layout-clearing loops
  indexed `takeAt()`'s Optional (one `clear_layout`); Qt enums scoped;
  the trapezoid shim resolved through `vars(np)`.  Run mypy in a fresh
  venv before claiming the gate, not against whatever the container has.

## 2026-09-09 · P3-19: the phone gets the Fit page (11 of 13)

- Bridge `fit(text, mode, preset)`: pasted (offset, dBc/Hz) text through
  `fit.load_pn_csv`, empty = the synthetic example; Leeson / locked /
  budget, plot + cursor.  Drawer tab "拟合 / Fit"; the tab count in
  `test_android_parity` is 11 on purpose.  Harness drives synthetic, a
  pasted CSV in another separator, and junk (refused in-band).
- MonteCarlo deferred (viable serially, but a phone-minute with no
  progress channel through the one-shot bridge reads as hung); Export out
  for good.  Reasons in `cairn/android-app.md` Parity.

## 2026-09-09 · P3 (part 1): engineering notation, config files, the `pllsim` command

- **Notation** (`guiutil.parse_number` / `fmt_number`): forms, `--set` and
  the sensitivity gate all speak `19.2M`, `680p`, `2ms`, `100k`; ratios
  between 1e-3 and 1e3 stay plain.  Parsing scales the decimal string, not
  the float, so a round trip is ULP-exact; an empty tuple shows as `()`
  because a blank box means None (the INL polynomial used to be unloadable).
- **Config files** (`config_to_json` / `config_from_json`, format
  `pllsim-config/1`): preset name + every form field as a JSON number,
  bit-exact round trip over all 18 presets; unknown preset or field refused
  by name.  Web download/upload, Qt Save/Load, phone text box (bridge
  `config_export` / `config_import`); see `cairn/android-app.md` Parity.
- **CLI** `pllsim` (`src/pllsim/cli.py`): presets / fields / analyze /
  simulate (+CSV record) / sweep (a refusal is a row) / corners / export /
  config (--out, --check); `--config FILE` + `--set` compose.  Tests drive
  main(argv) and check the numbers against the library it wraps.

## 2026-09-09 · P2-16: MASH-2 for SSPLL/SPLL measured, deferred

- Residue spans measured on the modulators: MASH-1 1 UI, MASH-2 2 UI,
  MASH-3 4 UI; shipped SSPLL/SPLL DTCs cover 1.02–1.60 UI, so MASH-2 would
  saturate all of them.  Refusal text corrected (it said 4–8 UI); decision
  and what it would take in `cairn/cross-domain.md`.

## 2026-09-09 · P2-15: every architecture has a literature anchor now

- Three `bench_*` presets close the gap the health check listed (CPPLL /
  ILCM / MDLL had none): Da Dalt & Sandner JSSC'03 integer-N CPPLL
  (311 MHz → 2.488 GHz, N = 8; anchor = L(1 MHz) −115 dBc/Hz, model −115.1;
  its 860 fs has no band in the abstract and a −115 1/f² profile cannot
  integrate to it over 12 k–20 M — quoted, not matched), Helal et al.
  JSSC'09 PILO (50 → 3200 MHz, ×64; 130 fs published, 130 fs time domain),
  Elshazly et al. JSSC'13 digital MDLL (375 → 1500 MHz, ×4; 400 fs
  published, 415 fs time domain).  ex14 parts 4–6, `BENCHMARKS` rows,
  tests, README/index, deck facts.
- Sourcing limit worth knowing: the sandbox reaches search summaries but no
  full text (IEEE, MIT dspace, cppsim, ADS all refused), so the integration
  bands are stated assumptions in each docstring; a reader with the papers
  should check them.  Every undisclosed circuit value is labelled.
- Two things the new rows exposed: the web and Qt benchmark pages each
  carried their own four-row list for the re-run button (both now derive
  from `presets.BENCHMARKS`), and the deck builder's Chinese label list is a
  third copy that refuses to build when it is short — kept, since labels
  are translations.
- The "still settling" detector (`engine.postprocess`) now compares
  cycle-to-cycle phase-error increments, not the phase std of the two
  halves: with the Dartizio divider's flicker in a 250k record the old
  ratio read 0.7–1.95 across seeds with the DTC gain trace fully converged
  (a spurious note on seed 1), while the increment ratio reads 1.00–1.02
  converged and 2.2 on a real 80k transient.  Unit test with a random-walk
  wander that trips the old rule.

## 2026-09-09 · P2-14: the bang-bang ADPLL's divider makes noise now

- `ADPLLConfig.div_pn_dbchz` / `div_pn_fc` (None = not modelled, and
  analyze() says so; tdc mode refuses them — no divider there; both or
  neither).  Linear model: `FlickerFloorPhase` through `h·fcw`, like the
  CPPLL; time domain: synthesized divider-edge jitter added at the BBPD
  every cycle, not accumulated in the count (mirrors CPPLL `jit_div`).
- Measured: adpll_bb_100m_10g with −160 dBc/Hz / 100 kHz (the CPPLL
  default) reads 139 fs time-domain (114 before), 154 fs linear (139) —
  N = 100.5 is 40 dB, a −120 dBc/Hz floor at 10 GHz is not negligible.
  Dartizio (N = 18.5) at −160 read 81 fs; −165 (a 28 nm assumption, the
  paper does not disclose it) keeps the time domain at 76 fs vs the
  published 77, linear 59.  Benchmark table, index.html and the deck
  facts refreshed.
- Tests: tdc refusal, both-or-neither, unset-is-said, −140 dBc/Hz raises
  jitter >1.5× in both domains.

## 2026-09-09 · P2-13: the tuning law says when it stops describing an oscillator

- New boundary `tuning-swing` (`core/boundaries.py` `TUNING_SWING_V` = 1.5 V,
  `tuning_law_railed` / `tuning_swing_exceeded`; `arch/base.tuning_notes` /
  `tuning_sim_notes` shared by CPPLL/SSPLL/SPLL).  analyze() notes an
  unbounded law asked for more than ±1.5 V from f0, or a set range that
  excludes fout; simulate() reads the control-voltage tail and names the
  rail or the parked voltage.  Sweep grid point `cppll-fout+10n` (N 250→260,
  v_op 4.0 V) exercises the flag; fires/quiet pairs in `test_boundaries.py`,
  mutation-checked by lifting the threshold to 150 V.
- Presets stay unbounded — decision and measurement in
  `cairn/cross-domain.md` ("A legal fout is not a reachable fout",
  correction note).

## 2026-09-09 · P1-B: CI hardening, and the FLL RTL that failed silently for releases

- **FLL RTL width bug** (`export/rtl/fsm.py`): `cycles` was a fixed 8-bit
  port, so N = 256 (bench_markulic16, 40 MHz → 10.24 GHz) truncated N itself
  to zero and every window read ferr = −16384.  ex13's INDEX carried
  `fll:FAIL` for that preset since the FLL export landed; nothing read the
  column.  Now `W_CYC`/`W_CNT` follow N (`golden.fll_widths`), the golden
  asserts its stimulus fits, a bit-true test runs N = 256 (red before the
  fix: 4033 mismatches), a structure test checks the emitted width for every
  FLL preset, and ex13 exits non-zero on any FAIL.
- **CI**: `test-minimum` job (3.10 + pinned floor numpy 1.24.4 / scipy 1.8.1
  / matplotlib 3.7.5, the phone's interpreter); main job `-n 4`; every
  workflow has `timeout-minutes` and `concurrency`; `setup-gradle@v4`;
  Dependabot for actions.  `test_conventions` takes its 400k cycles as an
  explicit argument instead of a default.
- **Windows**: `windows-exe-build.yml` is one reusable `workflow_call` with
  `builder: pyinstaller|nuitka`; the two entries are thin wrappers; the web
  smoke also polls `/_stcore/health`.  Not yet exercised on a runner — first
  manual dispatch after merge is the proof.
- **APK check**: the two heredoc Python blocks in `android.yml` are
  `packaging/apk_check.py` (ruff + mypy + 5 synthetic-zip tests).
- **What the floor leg found on its first run**: `tomllib` is 3.11+ (the
  docs test and `gen_roadmap` now fall back to `tomli` on 3.10), and its
  "4 skipped" were four *modules* — streamlit and PySide6 were not
  installed, so 97 tests vanished behind four items and the job would have
  gone green.  `tests/_require.py` + `PLLSIM_CI=1` in both test jobs make a
  missing optional dependency a failure; the floor job installs both GUI
  extras and refuses if one moves a pin.
- Pointer: plan file P1 items 6–8; tests 842 → 844.

## 2026-09-09 · P1-A: every field must move a number; forms reach every field

- **Field-sensitivity gate** (`tests/test_field_sensitivity.py`, marker
  `sensitivity`, runs in the parallel CI job): every editable field of every
  preset is perturbed — with a partner knob or a run context where the
  physics needs one — and must change analyze() or a 4000-cycle simulate()
  (records, notes, spurs, calibrator traces), or sit in INERT_OK with a
  reason that is itself re-checked.  What it found: ADPLL `nl2` drove the
  frequency law to NaN (per-volt coefficient on an LSB word); BBPD ignored
  `kdco_est_error` in both domains; both now refused at construction.
  What it taught: `fll_engage` is a *re-engage* threshold (the FLL starts in
  ACQ; hop tests exercise it); a bang-bang loop cannot see a 1.3× LMS step
  in 4000 cycles (10× can); `frac.bits` is invisible below ~2^bits cycles.
- **Bool fields reach the forms**: `enumerate_fields` emits kind="bool"
  (`divider_retimed`, ILCM `ftl`/`timing_cal` were unsettable from every
  surface); web/Qt/Android render checkboxes; config reference +3 rows.
- **Block configs validate** (`OscConfig`, DTC, TDC, sampler, filter, lock
  detector, DLF, Frac, CP): pure `__post_init__` validators, so
  `_revalidate` finally covers the widest part of the form; an AST test pins
  "no `__post_init__` derives state".
- **Export reports** what it could not compute (AMS settle-time fallback,
  flicker delta) instead of substituting silently.
- Corrections from the gate: the never-reached-fout tail window now scales
  with the record (a 4000-cycle run that converged from 5 MHz off read as
  unlocked); the stock-quiet test gives the BBPD loop 20k cycles because at
  8k it is still 200 kHz off — the note was right and the test was lucky.

## 2026-09-08 · Health check, and P0: the blind spots that contradicted our own rules

- A full audit (code/architecture, tests/CI/tooling, model/docs/product;
  26 findings, 22 recommendations, plan file) found the risk not in code
  quality but in verification blind spots.  P0 closes the ones that
  contradicted stated doctrine:
  - `docs/index.html` said **452 tests** against 770 — the count test only
    ever read the README.  It reads both files now.
  - The deck's binary check `importorskip`'d python-pptx, which CI never
    installed: it is in the `test` extras now, so it runs instead of skips.
  - The register promised a runtime note for every boundary; flicker-floor
    had none.  `postprocess` now takes the run's highest 1/f corner (shared
    `arch.base.flicker_corner_hz`, wired from all six engines — a spy test
    proves each one passes it) and notes when the integration band reaches
    below `flicker_floor_hz`.  Only ≥ 700k-cycle records can get there
    (Welch RBW must drop under fref/65536), which is why nothing stock ever
    showed it and why the sweep exemption stands.
  - Stale prose fixed: "both GUIs" → three surfaces; README gains its
    missing MDLL section; fref range 19.2–500 MHz (the 500 MHz bench had
    broken the old bound); cairn counts 48 grid points, 10 of 13 pages.
- v0.9.3 cut in the same pass: version bump + `docs/release-notes/v0.9.3.md`
  naming the 13 unreleased changes, index.html §11.23, deck rebuilt and
  renamed, roadmap regenerated.  Merging it is what tags the release.
- Findings held for P1+: Python 3.10 not in the CI matrix; bool config
  fields unreachable from every form; block configs without `__post_init__`;
  two silent substitutions in export; unbounded tuning laws; pure-Python
  per-cycle loops as the performance ceiling.  All in the plan file.

## 2026-09-04 · A loop that never reaches fout now says so (last audit hole)

- The fref/fout-edit audit's remaining hole: ILCM fout×2 and MDLL fout×2
  are legal integer multiples the oscillator cannot reach; the run railed
  and read as an ordinary result 12 / 2.4 GHz off target, no lock detector
  to hint.  `postprocess` now measures the tail frequency error against
  `f0` and appends a note; criterion (`never_locked`, fref/1000 over the
  last 5000 cycles) lives in `core/boundaries.py` and `compare_domains`'
  NotLockedError calls the same function.  All 15 stock presets stay quiet
  at 8k cycles (parametrized test); note reaches the bridge.
- Same audit, second finding: `MDLL.simulate` never validated the integer
  multiple (`analyze` and ILCM did), so fout×1.07 ran on a rounded N and
  reported 154 MHz off.  It refuses now, like the others.  770 tests.

## 2026-08-27 · The divider now follows the frequency plan (refuse → derive)

- Supersedes the refusal below as the *first* line of defense, on the
  user's call: frac.frac is fully determined by (fref, fout), so offering
  it as an input was offering a contradiction.  `apply_overrides` now
  derives it after every edit; `enumerate_fields` no longer offers it
  (config-reference regenerated, −4 rows); the phone's fref 52→104 edit now
  locks at fout in 2.0 µs, 143 fs.  The construction-time refusal stays as
  the backstop for hand-built configs.  755 tests.
- Also fixed for real: the page-harness FoM flake (2 of 3 runs) was the
  harness's `settled` releasing on the FIRST fill's reply — a discarded
  overtaken reply never writes dataset.seq, so after n fills the stamp
  always reaches before+n, and the wait now says exactly that.  2/2 clean
  full passes after; internal spur-page channel sweeps set frac directly
  and are untouched.

## 2026-08-27 · GUI overrides bypassed construction validation (phone find)

- fref 52→104 MHz on the spll_frac workbench (APK from run #17) left fout
  and frac untouched; the divider locks at (n_int+frac)·fref, 13 MHz from
  cfg.fout, FLL and PD fight forever, and the page showed 1.6 ns "jitter".
  The user-facing incarnation of the sweep's fabricated-gap pitfall.
- Root cause: `apply_overrides` edits with setattr, which never re-runs
  `__post_init__` — SPLL/SSPLL's designed refusal was bypassed; CPPLL/ADPLL
  had none.  Fixed: apply_overrides re-validates after every edit, all four
  fractional configs refuse the mismatch (with numbers + corrective action),
  bridge returns it in-band.  753 tests; details in `cairn/cross-domain.md`
  (Pitfalls).
- Harness note: android_page_harness flaked once on FoM (power field read
  at its default — input-commit race, pre-existing); clean full pass on
  re-run.

## 2026-08-27 · Campaign merged (#46 → main 9b57101); outage confirmed as metering

- The Actions refusal resolved the moment the repository went public: the
  same commits went green untouched (sweep 55/55 in 74 s on the runner,
  both matrix jobs).  Confirms the entry below — private-repo minutes, not
  code.  Squash-merged as `9b57101`; branch reset onto main.

## 2026-08-27 · PR #46 repurposed for the campaign; GitHub Actions refusing all jobs

- PR #46 (opened yesterday for the phone-verification record, never merged)
  already carried the five campaign commits, so it was retitled and its body
  rewritten to describe them instead of opening a duplicate PR.
- Correction: "CI green" for the campaign was **local only**.  Every GitHub
  run since `5d76689` (03:11 UTC) fails in ~2 s with no logs — jobs are
  created but never start, including a commit that touched no CI config;
  all-green through `6a232e0` yesterday.  Private repo → metered Actions
  minutes; evidence points at quota/billing, checkable only in the owner's
  Settings → Billing, not from here.  Nothing about the code is implicated.

## 2026-08-27 · Cross-domain consistency: comparator, boundaries, CI sweep

- The contract now holds (or is stated) across the parameter space, not just
  at 15 stock points.  `pllsim.validation.compare_domains` is the one
  comparator (five hand-copied test blocks retired onto it, tolerances
  unchanged); `BOUNDARIES` registers every capability limit with a runtime
  note all three GUIs show and the tolerance it earns; ~45-point sweep runs
  in its own parallel CI job with the contract: over tolerance with no flag
  = defect = red.
- 12 gaps pinned and re-measured every push.  Headline findings: CT peaking
  reaches 7.25 dB at the deepest synthesizable CPPLL loop; sspll_frac stock
  is a flat −6.8 dB (white DSM budget vs tonal truth at near-rational frac);
  SSPLL int-N (exact z-domain) robust everywhere swept.
- Two inline fixes: n_crossings counted alias images (stock SSPLL read 15);
  the jitter headline pair silently integrated different bands.
- The sweep caught its own harness twice (inconsistent frac configs
  fabricated 12–16 dB "gaps"; three wrong pins removed with reasons).
  Conclusions in `cairn/cross-domain.md`; boundary/gap tables generated into
  docs/roadmap.md.

## 2026-08-26 · Both calculators read correctly on a phone

- APK run #16 on main (`6f3a76c`) shipped the converter and the FoM tab;
  sideloaded and read on a device: 118.09 fs / 0.427271° from −45.5587 dBc
  SSB, and −249.91 dB from 77 fs at 17.2 mW.
- Measured by the user, not by CI — recorded with that provenance in
  `cairn/android-app.md`, same as the compiled-module confirmation before it.
- What it settles is the rendering and the feel, not the arithmetic: the
  suite already pins those numbers on every preset and against the published
  triple. A device agreeing with the host is expected; it would only have
  been news the other way.

## 2026-08-26 · FoM calculator (PLL jitter + VCO), three surfaces

- `core.fom`: `pll_jitter_fom` and `vco_fom`, plus the FoM_N and FoM_T
  variants when a ratio or tuning range is supplied.
- **Power is an input, never a computation.** pllsim models no current or
  supply anywhere, so nothing here can derive a FoM end to end; every surface
  says so rather than letting a reader assume the opposite.
- Anchored on a published triple rather than on arithmetic: Dartizio'23 gives
  77 fs, 17.2 mW *and* FoM −249.9 dB, all three already in ex14's docstring.
  Reproducing the third from the first two tests the formula against the
  literature. A second test asserts ex14 still says that, so the anchor
  cannot drift away from its source.
- The VCO FoM takes L (single sideband) and this package stores S_phi, so
  `vco_fom` accepts either by name and converts — the 3.0103 dB error cannot
  be made unnamed. Pinned by a test that shows the two paths differ by
  exactly that when the conversion is skipped.
- FoM_N has two sign conventions in the literature. We use
  `FoM − 10·log10(N)` (rewards a higher ratio) and print the formula beside
  the number on all three surfaces, so no reader has to guess which.
- Structural anchor for the VCO side, where no published triple was
  available: inside 1/f² the FoM must not depend on the offset it was
  evaluated at. That is the figure's whole purpose and it fails for any wrong
  exponent on the carrier term.

## 2026-08-25 · The compiled APK runs on a phone — 258.3 fs, measured there

- Sideloaded and analysed on a real device: the compiled modules import and
  produce the same 258.3 fs the host does. The chain from Cython through the
  NDK to a running phone is now closed end to end.
- Measured by the user on their device and reported here, not by CI. Recorded
  with that provenance in `cairn/android-app.md` — CI can show the objects are
  present and are the right architecture, and can never show an import worked.
- Not transferable past Python 3.10: above it Cython's generated C leaves the
  public API, so this has to be re-measured rather than carried forward.
- APK run #15 (`02938f8`) also produced both APKs carrying the new unit
  converter — interpreted 84.21 MB, compiled 87.38 MB.

## 2026-08-25 · A phase-noise unit converter, on all three surfaces

- `core.jitter.convert_phase_noise` turns any one of degrees / RMS jitter /
  integrated dBc into the other two at a given carrier. One pivot, sigma in
  radians; nothing here integrates anything.
- It returns **both** dBc conventions every time. They sit `HALF_POWER_DB` =
  3.0103 dB apart and the number alone does not say which one a source meant;
  reading a figure under the wrong one costs a factor of sqrt(2) in jitter.
  The SSB field is the one `AnalysisResult.ipn_dbc` carries, and a test ties
  the two together on every preset so they cannot drift apart.
- Exactly one input is accepted, by design: a three-field form that let two be
  "given" would quietly resolve contradictions in whichever branch ran first.
- Three surfaces, three form shapes, same numbers — see the Parity section of
  `cairn/android-app.md` for why Qt binds three live fields and the other two
  use a selector.
- The phone's version had a real out-of-order-reply race (every keystroke
  fires a call); each render is now stamped, and the browser harness waits on
  that stamp. The first version of that harness check passed against a stale
  readout, which is why it waits on a stamp rather than on text.

## 2026-08-25 · The compiled Android build becomes normal: two APKs per run

- `android.yml` now builds both packagings from one source tree — interpreted
  (.py from an sdist) and compiled (core/arch/blocks/calibration as .so from
  per-ABI wheels) — and uploads both.
- The failure mode that mattered is the second build reusing the first's pip
  output, which no log would reveal. The job opens both APKs and counts
  source vs objects under the modelling packages; either being wrong fails it.
- Scope widened from `core/` to all four modelling packages, the set the
  suite had already been run against compiled.
- `presets.py` deliberately left interpreted: its calibration doubles are
  findable in the constant pool by an eight-byte search, so compiling it would
  protect nothing. Measured, not assumed.
- Same application id for both, so they do not co-install. Left alone on
  purpose — `applicationIdSuffix` is the machinery just removed with the
  navigation flavors, and it should be asked for rather than reflexively
  re-added.

## 2026-08-25 · Cython cross-compile spike: the core ships as .so in a real APK

- Asked how reverse-engineerable the APK is. It is trivially so: `strings` on
  a compiled module prints the whole DSB convention docstring, and bytecode
  keeps line numbers and variable names.
- Built the answer rather than argued it. CI cross-compiled `core/` for both
  ABIs, checked the ELF machine type against the wheel tag, and the APK now
  carries 11 `.so` and no `.py` under `pllsim/core/`.
- The reason it was tractable: Android CPython is on **Maven Central**, the
  compiler is plain NDK clang, and cythonised pure-Python needs **only
  Python.h** — so nothing rebuilds numpy/scipy. All read from Chaquopy's
  source, since chaquo.com is unreachable here.
- Behaviour unchanged, by the project's own suite: 564 passed / 13 skipped
  with every `.py` deleted, `analyze()` still 258.3043 fs.
- Size was never the obstacle: 4.7 MB per ABI, ~11% of the APK. My first
  estimate was wrong by having guessed instead of compiling.
- Two traps: `--no-index` would have cut numpy/scipy/matplotlib off from
  Chaquopy's index, and installing a wheel by path puts the arm64 build into
  the x86_64 variant. Both in `cairn/android-app.md`.
- Bounds worth repeating: `app.js` stays plain text and presets are one
  `fields()` call away, so this protects formulas only.

## 2026-08-24 · The drawer wins; the tab bar and everything selecting it are deleted

- Comparison settled on a device: the phone keeps the left drawer. Removed
  the bar, the `?nav=` switch, both Gradle flavors, `BuildConfig.NAV_MODE`,
  the workflow's `variant` input, and the harness's two-shell loop.
  `:app:assembleDebug` is the only build again.
- Cheap to remove because both were deliberate a week ago: one set of buttons
  shared between shells (so deleting one was deleting CSS), and a page-level
  `?nav=` rather than a compile-time constant (so only three JS guards
  branched on it).
- Also fixed the Qt title clipping, which was **not** what I had assumed. The
  canvas does not crop: matplotlib resizes the figure to the widget. The IPN
  pie anchors its legend outside the wedges, so `tight_layout` leaves the
  axes on the left ~70% — and a title centred on *that* started at x = −77 px
  on a 666 px canvas. Font sizes are absolute points, so it only shows once
  the figure is drawn narrower than it is laid out for. Centred on the figure
  instead, and 4 window widths are now pinned by a test.
- Two more of my assertions matched my own comments rather than code (`?nav=`
  in the prose recording its removal) and mis-counted path parents. Same
  shape as the `setPointerCapture` one yesterday; both fixed to pin code.

## 2026-08-24 · Readout cursors on Qt and Android: every curve at once, plus Δ

- `plotting.figure_cursor_data()` extracts the axes rectangle in PNG pixels
  plus the curves, **from the rendered figure**, so no surface re-evaluates
  the model and no readout can drift from the drawn line.
- Qt: `PlotCursor` in `widgets.FigList`, on every data axes of every page.
  Android: the bridge ships the map with every plot and the full-screen
  viewer draws it.
- Measurements that changed the design, not decorated it: the tight crop
  costs 3.2 px of x (dropped it — map now exact to 0.3 px); the shared f grid
  and the arithmetic periodogram grid cut payloads 57→28 and 150→67 KiB; 4
  significant digits displayed −107.45 dBc/Hz as "−107.40", so 5.
- **Found a shipped bug:** the viewer's ✕ never worked. `setPointerCapture`
  moves the *click* target too, so the button's handler never ran. It went
  out in the drawer release because the harness tapped the scrim and the
  back button, never the ✕.
- Four of my own mistakes, all caught by measurement: a Qt slope test using a
  pair exactly one decade apart (where the division is invisible); a parity
  regex matching `setPointerCapture` inside its own explaining comment; path
  arithmetic pointing at a directory that does not exist; and a harness
  assertion comparing the readout against a preset the page was no longer
  showing, which I first mistook for an image-load race and "fixed" twice
  before noticing the failure never moved. See `cairn/android-app.md`.

## 2026-08-24 · Plots become zoomable: Qt gets its toolbar, Android a full-screen viewer

- Qt was missing `NavigationToolbar2QT` outright — `FigureCanvasQTAgg` had
  been there since the GUI was written, the toolbar never was. One change in
  `widgets.FigList` covers all 13 `set_figs()` call sites; one toolbar per
  figure, since a stack often holds two unrelated plots.
- Android cannot have a matplotlib widget at all (it is a PNG in a WebView),
  so: tap a plot → full-screen viewer, pinch / double-tap / drag / back.
- Double-tap goes to `naturalWidth / offsetWidth`, not a round number. The
  bridge renders 1153 px wide at dpi=130, which in a 412 px column is 2.80×
  native — a fixed 3× was already upscaling and softening the detail.
- Two old lessons re-applied without being re-learned: the viewer carries an
  explicit `[hidden] { display: none }` (it is `display: flex` over the whole
  screen — the busy-overlay bug would have been much worse here), and the
  plot click is delegated rather than bound per render.
- One defect found by thinking about the device, not the browser: the
  activity handles orientation itself, so rotating relayouts the image while
  the anchor origin still describes the old box. A `resize` listener
  re-measures.
- Two weak assertions caught by mutation and fixed: `findChildren` finds a Qt
  toolbar that was never added to a layout (invisible to the user), and
  `"closeLightbox()" in js` passed with the back-button branch deleted
  because the string also lives in the close button. Both now pin the
  load-bearing structure.
- web GUI deliberately unchanged; recorded under Parity in
  `cairn/android-app.md` so it reads as a decision, not drift.

## 2026-08-24 · Android gets a second navigation shell; both ship, build-time choice

- A left drawer that opens by horizontal slide, alongside the original tab
  bar. 412 px could not hold eight entries: the bar squeezed them to
  two-character stubs with the last few behind a scroll, and an entry you
  cannot see does not exist.
- **One shell over one set of buttons**: same `#tabs`, same `data-tab`
  markup, same `showTab()`; only CSS keyed on `html[data-nav]` and ~60 lines
  of pointer-drag differ. Every `#tabs button` selector and both parity
  regexes kept working untouched — that was the point, not a coincidence.
- Mode arrives as `?nav=`, not a compile-time constant, so the harness drives
  both in one run; the APK passes `BuildConfig.NAV_MODE` through the same
  query string. Two Gradle flavors (`assembleTabsDebug` /
  `assembleDrawerDebug`) with different application ids, so both install at
  once — comparison is the whole reason the bar was kept.
- Verified: harness green on both shells end to end; 4 mutations red,
  including the scrim reproducing the busy-overlay bug verbatim
  (`<div hidden id="scrim"> intercepts pointer events`). 3 new browser-free
  parity tests.
- One self-inflicted timeout worth remembering: `wait_for_selector` defaults
  to `state="visible"`, so waiting on `#scrim[hidden]` waits for a
  `display:none` element to become visible. Forever.
- Device-only, and said so in the PR: hardware back, gesture feel, cutouts,
  and whether the two APKs really co-install. See `cairn/android-app.md`
  (Navigation) — including that deleting the losing flavor is the finishing
  move once the comparison is settled.

## 2026-08-23 · IPN breakdown pie on the benchmark pages (all three surfaces)

- `AnalysisResult.ipn_shares()` + `plotting.plot_ipn_pie()`; `dominant_source`
  now derives from the former, so there is one ranking, not two.
- The pie's premise was checked before it was drawn: per-source integrated
  powers sum to `total` to 1e-9 on all five benchmarks, and the per-source
  jitters recombine in quadrature to the reported total (80.9 fs both ways
  on Wu'19). Both are tests, parametrized over every benchmark preset.
- Labels carry each source's own RMS jitter alongside its percentage,
  because a share of power is not a share of jitter — halving a 50%
  contributor buys 29% of the total, not 25%.
- Wired into Qt, web and the Android tab in the same change (the rule), and
  driven on each. 4 mutations verified red.
- Then extended from the 5 benchmark presets to **every** analyze(): the
  workbench carries it on all three surfaces, so it covers all 15 presets
  plus edited configs and selector candidates. Checked on each of the 15 —
  shares sum to 100.0000% including the degenerate ILCM case (3 sources,
  one at 97.9%), which is where a pie routine would fall over.

## 2026-08-22 · All five parity gaps closed, plus a Qt crash the audit surfaced

- The five app/Qt differences are fixed and each verified in Chromium; see
  `cairn/android-app.md` → Parity for the table and one **correction**: the
  bank table is empty in *all three* GUIs for stock presets, so that gap's
  user-visible consequence was smaller than the audit claimed.
- **New bug found while fixing:** Qt's Spurs page passed M straight into
  `simulate()`, and two of its own seven fractional presets are ADPLLs that
  take no `fine_oversample` — `TypeError` on either. All three surfaces now
  route through `simulate_kwargs`. Regression test mutation-verified.
- Measured, not assumed: M=0 shows nothing at fref; M=64 puts the reference
  spur at −111.9 dBc. That is what the web and app spectra were missing.
- The rule stopped being prose-only: `tests/test_android_parity.py` (16
  checks, browser-free, 3 mutations verified) and the committed
  `tests/android_page_harness.py`. `guiqt/widgets.py`'s third copy of the
  group labels is gone.

## 2026-08-22 · Rule recorded: a change is not done until all three front ends are checked

- `AGENTS.md` gains "Three front ends, one contract" — web / Qt / Android
  share `guiutil`, `presets`, `plotting` and the `arch/` signatures, so a
  shared change must be *run* on all three, with the exact command per
  surface (and the reminder to read the Qt skip count, not the silence).
  `CONTRIBUTING.md` carries the contributor-facing version plus what CI
  does not enforce.
- Two corollaries from this week's findings: a bridge method with no caller
  is half a feature (`bank`), and deliberate differences go in
  `cairn/android-app.md` → Parity so a decision is not read as a gap.
- **Prose-only so far.** The Android-page check needs the Chromium shim
  harness, which currently exists only in a session scratchpad; committing
  it (and a test asserting every `appbridge._METHODS` entry is referenced by
  `app.js`) is what would make this rule self-enforcing.

## 2026-08-22 · Android line paused after a parity audit against the Qt GUI

- v3+v4 merged (#38, CI + APK green). Android work stops here by request.
- Audited both GUIs side by side: 8/11 pages covered, and **5 within-page
  gaps** the page count hid — see `cairn/android-app.md` → Parity. The one
  that matters is the missing `fine_oversample_note` on the app's Spurs tab
  (an under-resolved M reads the spur low, silently); the one worth fixing
  everywhere is that only Qt passes `fine_oversample` to the measured
  spectrum — web and app both cannot show the reference spur there.
- Two earlier judgments **corrected by measurement**: Fit's synthetic-demo
  path needs no file picker and fits in <0.03 s; MonteCarlo runs serially
  at 0.88 s/chip (50k cycles) with `n_jobs=1`, so neither is blocked the
  way the first pass claimed. Correction note is in the topic note.
- `guiqt/widgets.py` still keeps a third copy of the form group labels.

## 2026-08-22 · Android app v4: Modulation and Drift tabs (8/11 Qt pages)

- appbridge grew modulate / drift / drift_info; EVM 0.98%→2.90% under 5%
  direct-path error (the ex17 sensitivity), drift lag 2.60% at the slew
  wall with the −71.4 dBc lag spur.
- Mutation lesson worth keeping: "lag(slow) < lag(fast)" survived a bridge
  that never injected the ramp — the lag *formula* carries the drift array,
  so monotonicity holds with zero simulation coupling. The discriminating
  assertion is "the calibrator tracked": peak lag strictly below total
  drift. Recorded in the test docstring.

## 2026-08-22 · Android app v3: Selector, Synthesis, Benchmarks tabs

- appbridge grew 7 methods + a selector→workbench candidate handoff: the
  synthesized candidate crosses via module state (`_CANDIDATES`), every
  consumer deep-copies, and all workbench methods take `candidate=`.
  bw_sweep reports requested-vs-returned (sweep_bandwidth silently skips
  infeasible UGB points — 5 asked, 3 answered must be visible).
- 4 new test groups, 5 mutations each red; Chromium end-to-end including
  the full handoff loop (candidate analyze 115→1014 fs via the form,
  back-to-presets restores). Coverage vs Qt: 6 of 11 pages in the app;
  the rest are listed with reasons in `cairn/android-app.md`.

## 2026-08-22 · mypy gate closed: files = ["src/pllsim"], 85/85, 0 errors

- export/ (24 errors) fixed at the *source*: FracConfig.dtc and
  SSPLL/SPLL.frac were annotated `"object | None"` since their creation —
  the type information died there, and every consumer error was fallout.
  Real types + a `_need()` narrowing helper in rnm_golden (restating what
  arch `__post_init__` validation already guarantees). `_DsmBase` gained the
  `step` contract its three subclasses always had.
- webgui/ (15) fixed: `HopResult.sim` object→`SimResult | None`;
  session_state round-trips annotated; arch-specific simulate kwargs go
  through a typed dict; 5_Fit's guard checked only one of two arrays.
- The files list collapsed to `["src/pllsim"]` — nothing is outside, so the
  roadmap's exclusion table is empty and gen_roadmap says so explicitly.
- Measurement trap logged: `cmd | tail; echo $?` reports tail's exit, not
  the command's — several earlier "exit=0" full-suite reads were unverified.
  pipefail from now on.

## 2026-08-22 · Android app v2: Spurs and Hop tabs

- appbridge grew 7 methods (spur_predict/spur_spectrum/spur_sweep/ref_spur,
  hop_check/hop/hop_stats); 6 new tests, each mutation-proven able to fail —
  including one whose first assertion over-specified the physics (in-band
  channels are a |NTF|~1 plateau, not a strict maximum at the smallest beat)
  and one that couldn't catch a dropped µs conversion until bounded both ways.
- Found en route: webgui Spurs page's "k max" input was read and passed to
  nothing for four releases — the decorative-parameter bug in the GUI layer.
  Removed.
- Both tabs driven end to end in Chromium against the real bridge.

## 2026-08-22 · Android app builds green; APK artifact produced

- `android.yml` run 2 on `7c7c5a6`: success in 2m45s after the sdist fix
  (run 1 died in Gradle 8 task validation — `install("../..")` trap, see
  `cairn/android-app.md`). Artifact `pllsim-debug-apk`, 84 MB, arm64+x86_64.
- Chaquopy resolved numpy/scipy/matplotlib for Python 3.10 from its own
  repo with pllsim's floors (`numpy>=1.24, scipy>=1.8, matplotlib>=3.7`) —
  the open question about its matplotlib version resolved itself green.
- Still unverified: touch on a physical phone (needs a sideload).
- Shipped as one PR (#36, two commits) rather than the planned two.

## 2026-08-18 · appbridge: JSON layer for the Android app (PR-1 of 2)

- `src/pllsim/appbridge.py` + tests: str→str JSON RPC over the existing
  `guiutil` machinery, in-package so pytest reaches it. 5 mutations each
  turned a test red before the suite was trusted.
- Found and fixed en route: `np.trapezoid` (numpy≥2-only) made the declared
  `numpy>=1.24` floor a lie; floors now measured — full suite green on
  Python 3.10 + numpy 1.24.4 + scipy 1.8.1, so `scipy>=1.8`.
- `GROUP_LABELS` moved webgui→guiutil (third consumer appeared).
- Conclusions to settle in `cairn/android-app.md` with PR-2.

## 2026-08-18 · Project Cairn initialized

- Initialized Project Cairn structure: `AGENTS.md`, `CLAUDE.md` (now the
  one-line `@AGENTS.md` stub), `.cairn/config.yaml`, `cairn/LOG.md`.
- Config: `git_policy: track`, `language: en`, graduation provider deferred
  (`none`), `migration_mode: start_fresh`.
- Retrofit, not greenfield: the 95 lines of always-read rules that were in
  `CLAUDE.md` (verify-do-not-infer, the generated-file table, the release
  mechanism, the two physics conventions) moved verbatim into `AGENTS.md`
  below the Cairn sections. Nothing was dropped — the pre-Cairn file is
  recoverable at `git show HEAD:CLAUDE.md`.
- No `cairn/ROADMAP.md` was created. `docs/roadmap.md` already fills that role
  and is *generated* (`docs/gen_roadmap.py`) so its numbers are measured; a
  second hand-written roadmap is the drift that file exists to prevent. See
  `AGENTS.md` → Reading order, step 4.
- `.gitignore` untouched: `track` writes no ignore rule, and no existing rule
  covered `cairn/`.
- Details: `AGENTS.md` and `.cairn/config.yaml`.
