# One-notch dial audit: what every field is declared to do

Current truth about `tests/test_field_dial.py` (2026-12-05, merged as #83).  The findings themselves are in `docs/roadmap.md`
(generated from `tests/field_dial_spec.py::FINDINGS`); this note is the
method and what was learnt building it.  The audit looks and records: no
file under `src/` changed.

## What it is

- Inventory: the seven reference presets of `docs/config-reference.md`,
  279 form fields (282 when the audit was taken, 272 before issue #97
  added `ref_pn_slope` to all seven; the counts in this
  section are that day's -- the live ones are in `docs/roadmap.md`).  Each
  has a row in `tests/field_dial_spec.py`: where one
  notch reads in analyze() and in simulate(), and under what condition.
- Beside it, since PR F: the 11 fields an architecture declares unused
  (`Config.unused_fields()`), on no form, dialled past the form to hold
  the declaration (`UNUSED`, `test_unused_fields_are_read_by_nothing`).
- Condition met: the declared reader moves.  Condition not met: the same
  notch is bit-identical in both domains.  A domain declared silent is held
  bit-identical too, so a single-domain row (36, each with a reason) or a
  finding row (22) goes red when the other domain starts reading the field.
- Other inventories dialled the same way: every simulate() option of each
  engine, the 12 `Corner` axes x 7 architectures, `selector.Requirement`,
  `LockDetectConfig`, the preset table, the config-file keys.
- Counts: 165 read in both domains, 39 conditional, 36 one domain by
  design, 18 refused by the config, 22 finding rows, 2 with no notch
  (`mode`).  15 findings in all.

## Why the older gate did not find these

`tests/test_field_sensitivity.py` passes a field that moves anything in
either domain, and counts a refusal as checked.  So a noise source one
domain ignores passes.  And it has never examined the ILCM or MDLL: its
signature holds `round(pm_deg, 6)`, their phase margin is NaN, nan != nan,
and every field "moves" (finding GATE; ILCM `osc.gain` sat behind it).

## Pitfalls met while building it

- **A gate that compares a fresh object with a used one compares nothing.**
  simulate() leaves the gain calibrator's state in the config, so the
  sensitivity gate's reused baseline differed from every perturbed run on
  the seven DTC presets and each simulate-checked field counted as moved
  (2026-12-12; `cairn/cross-domain.md`, "simulate() is not repeatable").

- **NaN in a signature makes a check vacuous.**  Compare NaN as equal
  (`field_dial._ns`).  Break-checked: without it the MDLL and ILCM rows
  go red.
- **A bang-bang loop needs a long run to read a small step.**  On
  `adpll_bb_100m_10p05g` a +10 % / +1 dB noise step first flips a decision
  after 1 700-12 900 cycles; at 4 000 every noise field looks simulate-inert.
  The audit runs that architecture at 20 000.
- **Any form edit moves a fractional preset by an ULP.**  `apply_overrides`
  re-derives `frac.frac`; `cppll_frac_38p4m_6g` goes 9696000.0 ->
  9695999.999999912 Hz of fractional offset.  Baselines must be built
  through the same path or every dialled fractional config differs before
  the field acts (the first run failed on dozens of rows for this alone).
- **"One notch" is not always the next integer.**  DTC `n_bits` 12 -> 11 is
  still inside the range (analyze moves 1e-10 dB, arithmetic); the first
  width that clips is 10 (CPPLL) or 8 (BBPD ADPLL).  MASH `bits` 24 -> 23
  moves the residue 2^-24 UI, below a DTC code.  Rows carry `step=` with the
  reason where the rule's notch is unreadable.
- **A condition can be "which band".**  `osc.band_step_hz` reads only when
  the target is not in the centre band; `cp.pfd_mode` only past ~1 GHz of
  start offset (at 600 MHz clamp and wrap still give the same run).
- **Parametrizing per field broke the README.**  282 + cases took the
  collected count from 1121 to 1608, outside the +-15 % band the README and
  the deck state it in.  Grouped per architecture (39 tests, 1160 total);
  each failure lists every failing row.

## Downstream copies (read 2026-12-05, nothing raised there)

- polar_tx@48b7f41 vendors 22 library files at 3d8611f (adpll.py extended,
  FracConfig lifted out of cppll.py); fmcw_radar gets them through it.
- d2d_link@5e9fae5 and Halo_Serdes main: `core/jitter.py`, `core/colored.py`.
- mmw60_trx@442fabd: no code, clock-profile files only.
- Findings in vendored files: IIR, TDCGE, INERT (its ADPLL rows), RAIL
  (its ADPLL rows), DIV0 -- all through polar_tx.

## Fix order (owner's decisions, 2026-12-06)

PR #83 (the audit) merged first so its declarations guard every fix: a
fixed row goes red until its declaration and the register are updated.
Decided: keep the corner `vdd` axis and say what it is; refuse unusable
options rather than drop them; unify `frac.dtc.gain_error_residual` with
simulate()'s gain error; hide engine-inapplicable fields from the forms with
compatibility for old config files.

- **PR A (done, no new model, 180/180 stock fingerprints bit-identical):**
  DIV0 (guard the ratio in the settle note), GATE (NaN-safe signature; it
  flagged ILCM `osc.gain` at once, now in its INERT_OK), OPTS (TypeError for
  DTC options without a DTC and for `mod_dp_gain` without `mod_freq`; the
  ILCM part went the other way, see the correction below), MDLLNL (MDLL
  refuses nl1/nl2), RAIL
  (`word_range_notes` for ADPLL and MDLL), FREERR (note past the lock
  range; the figure is left as computed), INV items 3-4 (config `arch` key
  checked; `frac.frac` re-derived only when the plan moved).
  Regressions: `tests/test_dial_audit_fixes.py`.  9 findings remain.
- **PR B (done, TDCGE; 180/180 stock fingerprints bit-identical):**
  analyze() reads `tdc.gain_error`.  Model and measurements in
  `cairn/cross-domain.md` ("TDC gain error"); regressions in
  `tests/test_adpll_tdc_gain_error.py`.  8 findings remain.
  Corrected the next day (the spur series stopped at 16 harmonics; found on
  polar_tx's LTE-20 loop) -- see the correction in `cairn/cross-domain.md`.
- **PR C (done, IIR; 192/192 stock fingerprints and 438/438 exported
  files bit-identical):** `adpll_bbpd_kernel`, export's golden engine and
  the bang-bang RNM top run `dlf.iir_lambdas`.  Regressions in
  `tests/test_adpll_bbpd_iir.py`; measurements in `cairn/cross-domain.md`
  ("Bang-bang loop at low margin").  7 findings remain.  polar_tx vendors
  `arch/adpll.py`, so it needs this one too -- not raised yet.
- **PR D (done for NL and DBL; 192/192 stock fingerprints bit-identical):**
  SSPLL/SPLL analyze() evaluates the tuning law at the operating point and
  both engines start at `v_for(fout)`; CPPLL analyze() carries the doubler
  duty error (fref/2 line, pump on-time noise).  Models and measurements in
  `cairn/cross-domain.md` ("Tuning-law non-linearity", "Reference doubler
  duty error"); regressions in `tests/test_tuning_law_linear.py` and
  `tests/test_cppll_doubler.py`; 18 reversions each red.  5 findings remain.
  Two things the findings had wrong, both mine: the SPLL's "never reached
  fout" was a start-voltage defect, not an unstable loop; and "-2.0 dBc at
  fref/2" was the Nyquist bin read 3 dB high.
  `frac.dtc.gain_error_residual` is its own change:
- **Gain error unified (done; no stock simulate() figure moves, the linear
  headline of the seven DTC presets does):** one rule, read from the
  configuration -- removed in both domains when a gain LMS adapts, kept in
  both when none does (`arch.base.dtc_gain_error`).  The four rows are
  conditional on `mu = mu_final = 0`; the three spur pages build their loop
  through `guiutil.spur_page_pll`, without the LMS.  Table, the Markulic
  correction, and what stays open in `cairn/cross-domain.md` ("DTC gain
  error: one rule").  Regressions in `tests/test_dtc_gain_error_unified.py`;
  25 reversions each red.
- **PR E (done, TEMP, CORNERF0, VDD; 181/192 stock fingerprints identical,
  the 11 that move are the corner rows of the analog presets):**
  temperature is `cp.temp_k` (new) / `sampler.temp_k` and reaches every
  thermal term of the linear model; the ILCM and MDLL analyze() read
  `osc.f0` and the tracking loop; the corner report states what the supply
  did and lists, under the table, what each corner made analyze() say that
  the design as given does not.  Measurements in `cairn/cross-domain.md`
  ("Temperature in the two domains", "Free-running error"); regressions in
  `tests/test_dial_audit_corners.py`.  4 findings remain -- two of them new.
  What the three findings had wrong or short, all mine:
  - TEMP named the CPPLL's resistors only.  Its pump's default noise was at
    290 K too, and the sampling loops -- recorded as "do move" -- moved by
    gm alone: their linear kT/C and resistor never read `sampler.temp_k`.
    And the figure "default 300 K" was 290.
  - The axis assigned kelvin outright, so 27.00 -> 27.01 C stepped every
    thermal source 0.15 dB.  It is a ratio from nominal now.
  - CORNERF0 said analyze() should be given the error.  Given it as a
    residual it would have reported +3.2 dBc for a loop that re-locks.
  New findings, not fixed: LFNOISE (no engine draws resistor noise),
  R3NOISE (SSPLL/SPLL analyze() has no R3 path).
  **Correction (2026-12-22), mine:** the heading above says 181/192 and 11
  corner rows.  That was the count after TEMP alone; the merged change is
  177/192, and the 15 that move are the 11 analog presets' corner rows plus
  the four ILCM/MDLL ones (`cairn/LOG.md` has it right).
- **PR F (done for INERT and the reference-page half of INV; 192/192 stock
  fingerprints and 438/438 exported files bit-identical):** each config
  declares what its engine can never use (`unused_fields()`: ILCM
  `osc.gain`; the TDC loop's `bb_jitter_rms_s` / `bb_meta_window_s`; the
  band bank on ADPLL, ILCM, MDLL).  `guiutil.enumerate_fields` leaves them
  out, so the three forms, the config file and the reference page do; a
  file written before still loads (`apply_overrides(from_file=True)`); a
  hand-typed edit is refused with the reason.  A corner whose axis scales
  only such a field says so (`corner_notes`: kvco on the ILCM).  The
  reference page ends each architecture with "Not on the form", from
  `guiutil.off_form_fields`, which raises on a field nothing explains.
  Regressions: `tests/test_dial_audit_forms.py`; the phone page is checked
  in Chromium (`android_page_harness.py`, `_hidden_fields`).
  Open: INV's other half, the two ADPLL preset names (owner's call).
- **Preset names (done 2026-12-22, owner: "rename, keep the old names as
  aliases"; closes INV; 192/192 fingerprints and 438/438 exported files
  identical):** `adpll_100m_10g` / `adpll_bb_100m_10g` are
  `adpll_100m_10p05g` / `adpll_bb_100m_10p05g`.  `presets.PRESET_ALIASES`
  maps old to new; `ALL_PRESETS` looks an old name up (`[]`, `in`, `.get`)
  and lists only current ones; `presets.adpll_100m_10g()` still exists.
  What comes back out is the current name: a loaded file's preset, a saved
  file, the CLI's output and export directory.  Regressions:
  `tests/test_preset_aliases.py`, `test_preset_names_match_their_configs`
  (now: every listed name matches its config, and the two aliases are
  exactly the names that do not).  Not renamed: release notes and old LOG
  entries (they describe the past), and `examples/ex05_adpll_fracn_100m_10g.py`
  (a file name, and it says fracn).
- polar_tx needs to re-vendor `core/engine.py`, `core/boundaries.py`,
  `arch/base.py` and `arch/adpll.py` to get PR A, and `core/tdcspurs.py`
  as well (with `adpll.py` and `boundaries.py` again) to get PR B.
  Raised 2026-12-11 as polar_tx#28, asking for bc64cb2 (not 475ef0d: the
  16-harmonic defect).  Overlay measured on their 48b7f41 first: no
  conflict, 72/72 of their ADPLL fingerprints and their 446 tests unchanged.
  Done the same day: polar_tx `de28ae4` (their PR #29) pins all 23 pllsim
  files at bc64cb2; checked from here (four verbatim files identical, the
  extended `adpll.py` differs only in their documented nine lines); #28
  closed.  fmcw_radar gets it when it re-pins polar_tx -- its call.
- `supply_ripple` with `pushing_hz_v = 0` is still accepted and inert
  (declared conditional) on every engine.
- **Correction (2026-12-06), mine.**  The audit recorded "supply_ripple is
  ignored on the ILCM because its config refuses pushing_hz_v", and I first
  fixed it by refusing the option.  The full suite then failed
  `test_supply_pushing_reaches_every_engine[ilcm_250m_12g]`: the ILCM kernel
  has applied pushing all along (`f_free = f0 + ... + pushing * v_sup`), and
  that test proved it by assigning the oscillator past validation.  The
  config's refusal ("would have no effect", added 2026-08 in 3bc8ad2 along
  with the knobs the ILCM really cannot honour) was the defect.  Fixed the
  other way: ILCMConfig accepts pushing_hz_v.  Lesson: a refusal is a claim
  about the engine and gets audited like one -- "refused" rows were taken
  at their word here, and one of the 18 was wrong.
- **All refusals checked (2026-12-06).**  Each of the 19 refused rows was
  assigned past `__post_init__` and run in both domains.  None is a wrong
  refusal.  9 claim "no effect" and have none (ADPLL `div_pn_*` in TDC mode,
  `kdco_est_error` in BBPD mode, ILCM `nl1/nl2/v_min/v_max/n_bands`).  The
  rest claim the engine would compute something wrong, and it would:
  ADPLL/MDLL `nl1/nl2` diverge (ADPLL `nl2 = 1e-3`: 1e45 fs; MDLL
  `nl1 = 0.5`: 21 ns), MDLL bands sit 125 MHz off.  Two messages were
  imprecise: the ADPLL band refusal said "accepted and never acted on"
  (corrected: the DCO sits in band 0, the TDC loop pulls in on a word moved
  2515 -> 12515 LSB, the BBPD loop settles 188 MHz off), and the shared
  SSPLL/SPLL MASH-order message names two causes where each architecture
  needs one -- a 2.46 UI DTC fixes the SSPLL's MASH-2 (3177 -> 138 fs), a
  6.4 UI DTC does not fix the SPLL's (3118 fs), whose problem is the
  bipolar mapping.  Left as is: both causes are true for some order.
- Held by `test_every_refusal_is_a_checked_claim` (claims in
  `field_dial_spec.REFUSAL_CLAIMS`).  "No effect" is checked under a supply
  ripple as well: pushing was inert in a quiet run, so a quiet-run check
  alone would have confirmed the ILCM's false claim.  Break-checked by
  putting that refusal back: red.

## Pitfall: a row that "moves" can hide the term that should (PR E)

`sampler.temp_k` was `D("total", "run")` and passed: the gm term moved in
analyze().  kT/C -- 178 of 208 fs on the SPLL -- did not.  A reader named
"total" says something moved, not that everything that should did.  Found
by printing each term's ratio against the temperature ratio; the
regression asserts every thermal term by name.

## Not done here

- wifi_trx_cal (the task's other half, and its issue #1) is a different
  repository and was not part of this session.

## Pitfall: hiding one field can strand the one beside it (PR F)

The finding listed `osc.band_step_hz` as read by nothing on the ADPLL, ILCM
and MDLL, and `osc.n_bands` there was an ordinary refused row.  With only
the step hidden, typing 2 bands into the form was refused with "OscConfig
band_step_hz must be positive" -- naming a box the form no longer had:
OscConfig validates before its owner, so the owner's "no coarse-band
search" never got to speak.  Both are declared unused now, and the refusal
of a typed edit is the architecture's reason.  Before hiding a field, dial
its neighbours and read the message a user would get.

A declaration is a claim like a refusal is (see the correction on
supply_ripple above), so it is checked like one: `unused_fields()` must
name fields the config has, each is set the way an old file sets it and
both domains and every exported file compared, and a field that is read
(`osc.gain` on the MDLL, declared unused as a break-check) goes red.

## Pitfall: a name is checked in more places than it is looked up (rename)

Making `ALL_PRESETS[old]` work was one line and covered 35 call sites.  It
did not cover the callers that test a name against a *derived* list before
they look it up -- the bridge's `bw_sweep` (`sweepable_presets()`), which
told an ADPLL it "has no loop retune_loop() can re-synthesize" -- nor the
three places a name comes back *out*: a
loaded file's preset is what each form selects by, and the phone's
`$("preset").value = r.preset` fails silently on a value its `<select>`
does not list, leaving a blank box over the previous preset's form.  So
the old name is resolved once at each entry (config loader, CLI, bridge
dispatch), and each entry is driven with the old name in a test rather
than trusted to share a helper; the phone page is checked in Chromium.

I first wrote that the spur page was such a caller, and pinned the
dispatch with a spur test.  It is not (it goes through `make_pll`): the
reversion "bridge passes the name through" stayed green, which is what
found it.  The test is on `bw_sweep` now.  A test named for a mechanism
proves nothing until the mechanism is taken away.



## LFNOISE and R3NOISE closed; SSREC, VHOLD, FINEDIV opened (2026-12-22)

Owner's decision: fix both resistor findings as one change, register what
blocked their verification as new findings and do not fix it.  Physics and
numbers: `cairn/cross-domain.md`, "Filter resistors" and "Three engine-level
gaps".  Register 2 -> 3 findings, none on a form field.

- A third new finding (FINEDIV) was added beyond the two the owner named:
  it turned up while checking that the resistors reach the fine record.
- The benchmark table's time-domain column is stored, not computed.  Two
  rows had drifted before this change with nothing to catch it (Gao 139 for
  a run that prints 122; Elshazly 415 for 412), and the page's hand-written
  copy had Gao's model columns swapped and Markulic-frac at 199.  All rows
  re-run; the page's table is now held to `benchmark_table()`.

## Pitfall: an acceptance test can be blocked by something that is not the change

"Every other source off: run == model" was the obvious check for LFNOISE and
it fails at 1.12 / 0.74 / 1.05.  The first prototype (noise added to the
capacitor voltages each cycle) made it worse *and* was wrong (61 fs for 45:
the hold aliases R3's wideband noise); the second was exact open loop and
still failed.  What separated "my source is wrong" from "the engine does
this to every such source" was running the oscillator alone through the
same engine.  Compare against a source already trusted before concluding
either way.

## SSREC, VHOLD, FINEDIV closed; FINEINTERP opened (2026-12-22, issue #96)

Owner's order: #96 first, as one change closing all three.  Physics and
numbers: `cairn/cross-domain.md`, "The oscillator integrates the control
voltage".  Register 3 -> 1 finding, none on a form field.

- The three pins became regression tests of the fixed behaviour
  (`test_sspll_record_is_the_phase_at_the_sampling_instant`,
  `test_engines_integrate_the_control_voltage`,
  `test_fine_run_is_the_same_loop`); each docstring says what the finding
  was.
- FINEINTERP is what stood under FINEDIV: with the factor-of-several gone,
  a 1-5 % under-read remained and has a closed form (sinc^2).  Registered,
  not fixed.
- Dial rows that moved: the lock detector's `down_weight` notch is 1 now
  (5 and 20 read the same on the new pull-in); nothing else.

## Pitfall: numba's cache is keyed to the kernel's file, not to its callees

Editing `blocks/loopfilter.py` left the cached `cppll_kernel` with the old
`lf_drive_fine` inlined, and "compiled != interpreted" failed on fine
records only.  An afternoon went to FMA, SVML and inlining before the cache
was suspected.  After editing anything a kernel calls:
`find src -name "*.nbi" -o -name "*.nbc" | xargs rm -f`.  CI builds from a
clean checkout and cannot show this.  (Also in `cairn/compiled-kernels.md`.)


## Pitfall: an exactness test whose cases all sit on one side of a branch

The #96 break-checks ran 24 mutations; 22 went red and two survived: moving
the slow-mode switch in `lf_pulse` / `lf_drive_fine` from |w|T = 0.5 to 1e-9
left 68 exactness tests green.  The tests were exact to 2e-10 against a
matrix exponential and still could not tell which branch a mode took: the
slowest pole among their four filters sits at |w|T = 0.012, where the
cancelling quotient is good to 1e-14.  A branch is pinned only by a case on
each side of it *at a tolerance the wrong branch misses* --
`test_a_pole_far_slower_than_the_step_keeps_its_digits` (poles at 1e-7 to
1e-4 of the step, rel 2e-14; the quotient is 2e-11 off at 1e-7).  The first
guess at that error, eps/|w|T = 2e-9, was a hundred times too large (the
slow mode carries a few percent of the output); the docstring states the
measured figure.

## `ref_pn_slope` added, ILCMWRAP opened (2026-12-22, issue #97)

One field on all seven reference presets (rows "total" / "run", the generic
10 % notch reads in both domains): 272 -> 279 fields, 182 -> 189 passes.
Physics: `cairn/cross-domain.md`, "The reference's close-in slope".

- An old config file loads with the field at its default; the forms test
  now says which fields a file may lack (`{"ref_pn_slope"}`) rather than
  demanding every current field be in it -- a rule that would have gone red
  on the next added field whatever it was.
- ILCMWRAP (wrong-quiet, `test_ilcm_wraps_about_the_grid_not_the_injection`):
  the ILCM kernel wraps its phase about the ideal grid, not about the
  injection it follows, so a reference wandering past pi at the output is
  counted as thousands of slips.  Registered with its two-line fix
  described; not applied, because it moves every ILCM record in the last
  bit and the owner's order for #97 was a small change.  Findings 1 -> 2.
