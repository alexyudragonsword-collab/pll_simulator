# Fit notes: when `fit_closed_loop` says its numbers are not measurements

Current truth about `pllsim.fit.fit_closed_loop`'s residual and `notes`,
established 2026-12-23 for issue #98 with `tests/test_fit_notes.py`.  The
estimators themselves (onset, plateau, f_3db, peaking -> zeta -> UGB, skirt
as seen) did not change: every figure they return is the one main returned.

The last section is about the other fit, `fit_leeson`: its window and its
own notes (issue #107, 2026-12-24).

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

## `fit_leeson`: a window, and what the data does around the fit (issue #107, 2026-12-24)

The part of #107 that does not need the table.  `tests/test_fit_window.py`.

**What changed.**  `fit_leeson(f, ldbc, pn_foffset, *, f_min=None,
f_max=None)` fits the points with `f_min <= f <= f_max` (inclusive; at
least 4, else refused) and reports the deviation over *everything it was
given*: `worst_db/worst_f` inside the window, `outside_db/outside_f`
outside it, `f_lo/f_hi/n_points/n_given`, and `notes`.  Without a window
the returned numbers are the old ones exactly (held against a copy of the
old eight lines).  `LeesonFit.ldbc(f)` is the fitted curve.

**Why a window is not a convenience.**  The issue's table (Leeson + a
+4.8 dB hump at 3 MHz) on `spll_100m_8g`, oscillator's share of the output
phase power, fit against table:

| fitted on | share | residual in window | outside |
|---|---|---|---|
| everything | -1.98 dB | 1.42 dB rms, +4.3 dB at 2.81 MHz | -- |
| `f_max=1e6` (below the hump) | +6.84 dB | 0.03 dB rms | -30.4 dB at 100 MHz |
| `f_min=1e6, f_max=1e7` | -0.28 dB | 1.54 dB rms | +4.7 dB at 10 kHz |

The oscillator's part of the output peaks at 2.4 MHz.  The fit with the
*best* residual is the worst of the three, and the one that is right where
it matters is 4.7 dB off close in.  Hence the sentence in the docstring and
on all three front ends (`LEESON_CAVEAT`): compare with the data around
the loop bandwidth.

**The notes.**
1. Window left points out: how many, the range, the worst deviation
   outside -- "the triple describes the window, not the curve".
2. *Not a Leeson shape*: some stretch of the curve (a third of a decade,
   widened up to a decade on a sparse table so it holds 3 points) stands
   more than `max(1.5 dB, 4.5 sigma/sqrt(n))` from the curve's own median
   deviation.  sigma is read from point-to-point differences.
3. Only a 1/f^3 term found (`k3 > 0, k2 == 0`): `OscConfig` holds flicker
   as a corner on the 1/f^2 term, so the triple silently carried neither.

Calibration of note 2 (400 seeds per cell before the thresholds were set):
false alarms on Leeson + scatter: none at 0.3 and 0.5 dB for 12-800
points; at 1 dB at most 4 of 400; at 2 dB up to 13 of 400 on 12 points.
A +3 dB hump is found from 5 points a decade up on clean data and 100/100
through 0.5 dB of scatter at 50 and 200 points (79/100 at 20 points); a
+1.0 or +1.8 dB hump is not reported, by design (`SHAPE_MIN_DB = 1.5`
is on the stretch's mean, which a narrow hump only partly fills).

**Finding (not fixed): the estimator reads low under scatter.**  NNLS on
the relative error sits under log-normal scatter by 1.5 sigma^2 nepers:
-0.09 dB at 0.5 dB of scatter, -0.35 dB at 1 dB, -1.39 dB at 2 dB
(200 seeds, 400 points; held in the test file as a known figure).  It is
older than this change and independent of the window.  A fit in log
space would remove it and would also move every number this fit has ever
returned; that is a separate decision.

**Front ends.**  Web, Qt and the phone each have two boxes (empty or 0 =
no limit; `fit.parse_window` reads all three), show the window and both
deviations as rows (`LeesonFit.deviation_rows`), the fit's notes, then
the caveat, and draw the curve over all the data with the window shaded
(`LeesonFit.draw`).  An unusable window is refused in all three.  The
synthetic example every page opens with is a *locked* spectrum; in Leeson
mode it is 21.9 dB rms from its fit and said nothing before -- it now
opens with the shape note.  Parity, deliberate: the caveat is bilingual on
the web page only; Qt and the phone show notes in English, as they
already did for the locked fit.

Pitfalls (contains: pitfall):

- **Measure a deviation against its own level, not against zero.**  The
  first shape criterion compared the stretch's mean deviation with zero and
  fired on plain Leeson + 2 dB scatter 400 times in 400 -- the fit sits
  1.4 dB under such data everywhere (the bias above), which is a level,
  not a shape.  Found by the false-alarm table, not by reading.
- **A fixed span never fires on a sparse table.**  A third of a decade
  holds one point of a 12-point table; the span now widens until it holds
  three, up to a decade.
- **A window with only the flicker slope hands over nothing.**  The
  issue's table fitted on 0.3-30 MHz gives `k3 = 0`; the mirror case
  (`k2 = 0`) gives `pn_dbchz = -403` and `pn_f1f3 = 0` -- a triple that
  describes no oscillator, returned without a word until note 3.

- **A new test can break the floor job and nothing local says so.**  The
  first push of this file used `np.trapezoid` (numpy >= 2) and read
  `axvspan`'s patch as a Rectangle (a Polygon before matplotlib 3.9); both
  pass here and fail on the pinned floor (numpy 1.24.4 / scipy 1.8.1 /
  matplotlib 3.7.5).  Caught before the PR by building that stack:
  `uv venv --python 3.10 X && uv pip install --python X/bin/python
  numpy==1.24.4 scipy==1.8.1 matplotlib==3.7.5 pytest`, then
  `PYTHONPATH=src X/bin/python -m pytest <file>`.  Thirty seconds.

Not done: the table itself (`OscConfig.pn_table`, the other half of
#107); the bias above; ex16 does not demonstrate the window.

Correction, same day: the table is done -- `cairn/cross-domain.md`, "A
tabulated oscillator".  The other two still stand.
