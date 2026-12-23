# Fit notes: when `fit_closed_loop` says its numbers are not measurements

Current truth about `pllsim.fit.fit_closed_loop`'s residual and `notes`,
established 2026-12-23 for issue #98 with `tests/test_fit_notes.py`.  The
estimators themselves (onset, plateau, f_3db, peaking -> zeta -> UGB, skirt
as seen) did not change: every figure they return is the one main returned.

## What was wrong

The estimators need a flat plateau and a visible peak and return numbers
either way.  The only quality figure, `residual_db_rms`, could not tell the
two cases apart, because it was wrong on its own terms:

- the template was `plateau*|H|^2 + skirt_as_seen*|1-H|^2 + floor`, and the
  skirt *as seen* is fitted to the data beyond the corner, which already
  contains the plateau's roll-off -- so that tail was counted twice;
- with no peak the damping pins at 8, `|1-H|^2` then falls only as f^2, and
  the skirt's 1/f^3 term grew back into the band.

Measured: 2.3-2.7 dB on spectra drawn from the template's own family that
the estimators read to within 5 % in UGB; 4.7-17.6 dB on every stock
preset.  The 2 dB threshold the issue proposes would have fired on
everything.

## The residual now

Template `min(plateau*|H|^2, skirt_as_seen) + floor`: the skirt takes over
where it falls below the shaped plateau and is bounded by it elsewhere.
Taken over `f >= f_onset/10` -- the low edge of the window the plateau is
read in; the close-in rise below it is outside what the estimators claim.
With no onset found, over the whole record.

The issue's literal wording ("bound the skirt term by the plateau at the
corner", i.e. `min(skirt, plateau)*|1-H|^2`) was tried first: 1.7-4.4 dB
across the family, 2.0-2.3 on the good fits -- it does not separate them.

## Calibration (the template's own family, where the truth is known)

Plateau through a 2nd-order type-II loop, Leeson oscillator through 1-H,
zeta 0.4-3, oscillator's 1/f^2 level at the UGB -15/-6/0/+6 dB against the
plateau.  The table is `FAMILY` in the test file; in words:

| oscillator at the corner | UGB fit/true | PM error | residual | notes |
|---|---|---|---|---|
| <= -6 dB, zeta <= 1 | 0.99-1.07 | <= 11 deg | 0.33-1.28 dB | none |
| 0 or +6 dB, zeta <= 1 | 1.07-1.69 | 3-24 deg | 0.55-5.4 dB | every case carries one |
| any, zeta >= 1.5 | 0.98-1.04 | <= 6 deg | 0.14-0.30 dB | damping at the top |

Thresholds (named constants in `fit.py`): residual 2.0 dB, plateau slope
3 dB/dec, damping range 0.2..8.

That table is noiseless.  With 0.5 dB of instrument noise, zeta 0.4-1.0,
forty seeds each (pinned with loose windows):

| oscillator at the corner | carry a note | |
|---|---|---|
| <= -6 dB | 22 of 320 | all slope notes; 13 at zeta 1.0 / -6 dB, where the slope sits just under 3 |
| 0 dB | 137 of 160 | the hole is zeta 0.6: 19 of 40, UGB 16-23 % high |
| +6 dB | 160 of 160 | |

So the two ends hold under noise and the middle does not: a spectrum whose
oscillator *equals* the plateau at the corner can come back 20 % high in
UGB with nothing said.

## The notes

1. **No roll-off found** -- the onset is then *assumed* at mid-range.  Two
   sentences: "no half decade falls faster than 12 dB/dec" (the spectrum)
   and "only N points, too few" (the 5-point running mean; `f.size < 20`).
2. **Sloping plateau** -- |slope| > 3 dB/dec over `[onset/10, onset/4]`.
3. **Damping at an end of its range** -- top: no peak, 90 deg is the limit
   (this is the issue's example); bottom: more peak than a 2nd-order loop
   shows at zeta 0.2.
4. **Residual > 2 dB**, with the band and the worst offset.

## Pitfalls

- **The issue's own example is not caught by the residual, and cannot be.**
  True UGB 0.38 MHz / PM 79 deg, fitted 0.21 MHz / 90 deg -- and the new
  template fits that spectrum to 0.31 dB.  A loop whose oscillator takes
  over before the corner *is* the spectrum of a heavily damped loop with a
  lower corner.  The old residual (5.49 dB) flagged it only because it
  flagged everything.  What gives it away is the missing peak; the
  top-of-range note says both readings and quotes the skirt against the
  plateau at f_3db (+1.0 dB there).
- **Read the plateau's slope below the loop's own peak.**  Across the whole
  in-band window `[onset/10, onset/2]` the flank of a zeta-0.6 peak is +3.4
  dB/dec with a perfectly flat plateau under it: the first cut of the slope
  note told four clean family members they had no plateau.  Found by the
  calibration table, not by reading.  The lower 0.4 decade still carries
  about +1 dB/dec of it, so the check is not symmetric: -4 dB/dec of real
  tilt passes, +2 does not.
- **Silence is not a verdict.**  `cppll_frac_38p4m_6g`: no note, PM read 85
  deg against a true 51 (a third-order loop whose peak is half filled).
  Thirteen of the eighteen stock spectra have no peak to read at all.  The
  notes say what the estimators did not find; they do not certify what
  they did.  `CENSUS` in the test file pins what each preset is told.
- **A front end that prints a fit without its notes has a parity gap.**  Qt
  showed neither the residual nor the budget attribution's notes, both of
  which the web page and the phone had.  All three now show the same
  lines for the demo spectrum they open with (residual 0.75 dB, the
  top-of-range note).

## Not done

- A fit with a known loop shape (the issue's "later, perhaps"): fit only
  the source levels and let `analyze()` supply H.  `attribute_budget` is
  most of the way there.
- The peaking estimate is biased low on a noisy spectrum and the 2nd-order
  zeta -> PM relation is systematically off for third-order loops.  Neither
  is new and neither is touched here.
