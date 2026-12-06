# One-notch dial audit: what every field is declared to do

Current truth about `tests/test_field_dial.py` (2026-12-05, merged as #83).  The findings themselves are in `docs/roadmap.md`
(generated from `tests/field_dial_spec.py::FINDINGS`); this note is the
method and what was learnt building it.  The audit looks and records: no
file under `src/` changed.

## What it is

- Inventory: the seven reference presets of `docs/config-reference.md`,
  282 form fields.  Each has a row in `tests/field_dial_spec.py`: where one
  notch reads in analyze() and in simulate(), and under what condition.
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

- **NaN in a signature makes a check vacuous.**  Compare NaN as equal
  (`field_dial._ns`).  Break-checked: without it the MDLL and ILCM rows
  go red.
- **A bang-bang loop needs a long run to read a small step.**  On
  `adpll_bb_100m_10g` a +10 % / +1 dB noise step first flips a decision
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
  DTC options without a DTC, `supply_ripple` on the ILCM, `mod_dp_gain`
  without `mod_freq`), MDLLNL (MDLL refuses nl1/nl2), RAIL
  (`word_range_notes` for ADPLL and MDLL), FREERR (note past the lock
  range; the figure is left as computed), INV items 3-4 (config `arch` key
  checked; `frac.frac` re-derived only when the plan moved).
  Regressions: `tests/test_dial_audit_fixes.py`.  9 findings remain.
- B: TDCGE.  C: IIR.  D: NL, DBL, gain_error_residual.  E: TEMP, CORNERF0,
  VDD note.  F: INERT (form hiding), INV items 1-2.
- polar_tx needs to re-vendor `core/engine.py`, `core/boundaries.py`,
  `arch/base.py` and `arch/adpll.py` to get PR A; not raised there.
- Pitfall: `supply_ripple` with `pushing_hz_v = 0` is still accepted and
  inert on the engines that do have pushing (declared conditional).  Only
  the ILCM, whose config refuses pushing outright, refuses the option.

## Not done here

- wifi_trx_cal (the task's other half, and its issue #1) is a different
  repository and was not part of this session.
