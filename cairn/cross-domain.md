# Cross-domain consistency: the comparator, the boundaries, the sweep

Current truth about how the linear-model-vs-time-domain contract is verified
and where its limits are.  Established 2026-08-27 (the parameter-space
validation pass); supersedes the scattered per-test knowledge before it.

## The machinery

- `pllsim.validation.compare_domains(pll, n_cycles, seed, ...)` is the one
  comparator.  Band clipped to [3×RBW, 0.45·fs] with every clip recorded;
  thin bins in `skipped`, never dropped silently; same-band jitter for both
  domains; boundary flags computed from `pllsim.core.boundaries` predicates.
- `validation.BOUNDARIES`: each capability limit as (code, predicate,
  extra_db, statement).  The engines' runtime warning notes and the sweep's
  tolerance contract call the *same predicates*, so warning and test cannot
  drift apart.
- `tests/test_cross_domain_sweep.py` (marker `sweep`, own CI job, ~5 min in
  parallel with the 18-min main jobs): 48 operating points across UGB,
  frequency-plan, near-integer-fraction and secondary axes.  Contract per
  point: worst band deviation < base_tol + extra_db of declared-and-active
  flags; over base with no flag = model defect = red; declared flag not
  firing = red.
- `validation.CROSS_DOMAIN_GAPS`: 12 pinned gaps (6 since issue #96, see the
  last section), re-measured every push,
  drift in *either* direction fails (better means the pin is stale).
  Rendered into docs/roadmap.md by gen_roadmap.py — constants only, the
  generator never simulates.

## Physics conclusions (measured, 120k cycles, seed 1)

- **CT peaking (CPPLL/SPLL)**: deviation grows in the fref/8..fref/4 bands,
  with UGB/fref *and* with filter shape (PM 45 vs 58 differs ~1 dB at equal
  UGB).  2.1 dB at the stock 1/20 point → 7.25 dB at fref/9.6, the deepest
  loop the synthesizer will build.  ct-approx boundary fires at fref/10
  (same threshold as the long-standing note); the knee below it is pinned as
  gaps.
  **Note (2026-12-22):** part of this is the engine, not the model -- see
  VHOLD in "Three engine-level gaps" below.  Not re-measured here.
  **Correction (2026-12-22, issue #96), mine.**  Re-measured, and it was
  nearly all the engine.  With the oscillator integrating the control
  voltage the stock point reads 0.71 dB and the fref/9.6 loop 1.72 dB (7.25
  before); the six "knee / peaking / filter-shape / pulse-shape" gaps read
  0.21-1.42 dB and are out of the register; `ct-approx` earns no allowance
  (5.5 -> 0).  "Deviation grows with UGB/fref and with filter shape" was a
  description of the hold, whose loss follows the filter's time constants
  against Tref.  See "The oscillator integrates the control voltage" below.
- **dsm-tonal**: the model budgets DSM/DTC residual as white
  (ShapedQuantization); the truth is deterministic and tonal.  For
  near-rational fractions the tones sit at frac-related offsets outside the
  band, so the in-band PSD reads *below* the model — sspll_frac stock is a
  flat −6.8 dB (127 vs 272 fs same-band), pinned.  The frac_spur table is
  the deterministic complement; the double-count is a deliberate
  conservative budget, now stated instead of latent.
  **Correction (2026-12-12), mine.**  The 127 fs run behind that figure had
  its gain LMS on and an exact DTC: there was no residual in it for the
  model's 1 % to be the white version of.  The comparison was between two
  circuits.  With one rule for both (below) the stock point reads 1.29 dB.
  The white-against-tonal gap is real, but only for an error nothing
  corrects: LMS removed, 272 against 142 fs, 6.72 dB -- pinned there
  (`sspll_frac-lms-off`).  The old 6.84 and the true 6.72 are close because
  1 % adds little in band in the time domain either way; that is the
  coincidence that kept the wrong explanation plausible.
- **BBPD**: +3.3 dB in-band at stock, inside the +2..4 dB the docs always
  claimed; boundary allowance 1.5 dB over the 3.0 base.
- **SSPLL (exact z-domain) is robust everywhere swept** — the discrete
  model's whole point, now demonstrated rather than asserted.
- **ILCM/MDLL robust on the frequency-plan axis** (0.5–3.5 dB); MDLL's
  fref×2.0 point sits at 3.45 vs its 3.5 tolerance and is pinned.

## Pitfalls (contains: pitfall)

- **The gate and the product compared different records for a year.**
  Reported from the field: the MDLL's frequency-domain and time-domain
  views disagreed on the APK and the Windows exe.  They did, by 8–11 dB, and
  the sweep was green the whole time because it was reading a different
  record.  `plot_pn_breakdown` drew `sim.f_psd`, sampled once per reference
  edge; the grid named `psd_source="fine"` for the MDLL points by hand, with
  no comment saying why.  Measured on `mdll_150m_2p4g` over one identical
  300 kHz–67 MHz band: the reference-edge record reads −11.5/−9.3/−8.6/
  −8.0/−7.7/−7.0 dB against the model, the oversampled one −3.2…−1.8.
  Physically the reference-edge record samples the phase exactly where edge
  replacement just realigned it, so it misses the intra-period accumulation
  that *is* the MDLL's jitter — which is why `attach_fine` had already
  replaced `jitter_fs` from the oversampled record and said so in its
  docstring.  The result object reported one record and drew another.
  `SimResult.reported_psd` is now the single answer and both callers defer
  to it; `tests/test_psd_record_shown.py` pins that the drawn curve is the
  record the number came from, and that the grid never names a record again.
- **Swapping the compared record changes the estimator's variance, and that
  looks exactly like a model gap.**  Routing the comparator to the fine
  record made `ilcm-fref-x2.0` read 2.37 dB against a 2.0 base with no flag
  — a "model defect" by the sweep's own rule.  It was not: the fine record
  was a single full-length periodogram, ~5.6 dB spread per bin, and its
  lowest band held 32 points.  Across seeds 1–5 that band read +2.37, +1.56,
  +1.22, −0.50, +1.97 dB.  `attach_fine` now stores a Welch estimate of the
  same trace beside the periodogram — resolution for the spur table, segment
  averaging for the comparison, which is what the tolerances were set
  against — and the worst-band spread over the same five seeds fell from
  2.87 dB to 0.73 dB (0.92–1.65).  Pinning that 2.37 as a gap, or widening
  ILCM's base, would both have recorded noise as physics.
- **A sweep harness can fabricate its own gaps.**  Scaling fref on a
  fractional preset without keeping `cfg.frac.frac` consistent locks the
  loop to the configured fraction, MHz away from cfg.fout.  Every
  "off-plan fractional configs never lock" conclusion from calibration, and
  three 12–16 dB adpll_bb "gaps" briefly pinned, were this bug.  With
  consistent configs those points sit at 3.7–4.7 dB inside their flagged
  allowance.  The not-locked guard caught it; the wrong pins were removed
  with the reason recorded in place.
- **The fabricated-gap construction was reachable from every GUI** (found
  on a phone the day the campaign merged: fref 52→104 MHz on the spll_frac
  workbench, fout/frac untouched, "jitter" 1.6 ns).  `guiutil.apply_overrides`
  edited configs with `setattr`, which never re-runs `__post_init__` — so the
  construction-time refusal SPLL/SSPLL already had was bypassed, and
  CPPLL/ADPLL had no such refusal at all.  Since 2026-08-27: apply_overrides
  re-validates (children first) after every edit, all four fractional configs
  refuse a fout/fref/frac mismatch with the numbers and the corrective action
  in the message, and the bridge hands that refusal to the page in-band.
  Later the same day the fix moved a level up, on the user's call: frac.frac
  is *derived* from (fref, fout) on every GUI edit and no longer offered as
  an input, so the contradiction cannot be typed at all — the refusal stays
  as the backstop for hand-built configs.  Deliberate frac-vs-plan mismatch
  experiments now require the library, which is where they belong.
- **A legal fout is not a reachable fout** (2026-09-04).  ILCM/MDLL accept
  any integer multiple, but their digital tuning ranges are finite: fout×2
  railed the ring and the run read as an ordinary result 2.4 GHz off, with
  no lock detector to say otherwise.  `postprocess` now checks the tail
  frequency error against `f0` with the same `never_locked` predicate the
  comparator's refusal uses (fref/1000 over the last 5000 cycles) and notes
  it.  Analog loops with unbounded tuning laws (no v_min/v_max set) still
  follow fout anywhere — physically optimistic, numerically self-consistent,
  a modelling-range statement rather than a defect.
  - *Correction, 2026-09-09:* it is now a **stated** modelling-range
    boundary, `tuning-swing` in the registry.  analyze() notes when fout
    needs more than ±1.5 V (`TUNING_SWING_V`) of travel from f0 with no
    range set, or lies outside a set range (the varactor rails); simulate()
    reads the same from the run's own control-voltage tail (which rail, or
    "parked at +4 V").  The health-check plan's first idea — give the
    presets v_min/v_max — was **rejected after measuring** the operating
    points: every stock loop sits 0.6–1.0 V from f0 and the GUIs' default
    −100 MHz hop travels 1.67 V on a 60 MHz/V oscillator, so any physical
    range turns the hop page into a rail demonstration.  The coarse band
    bank is the physical answer to that hop, and it is a separate feature;
    the presets stay unbounded and say so when it matters.
- **MASH-2 for the SSPLL/SPLL, evaluated and deferred (2026-09-09, P2-16).**
  Measured with the modulators themselves (200k steps, three fractions):
  a MASH-1 residue spans exactly 1 UI (rms 0.29 UI), MASH-2 spans 2 UI
  (±1, rms 0.41), MASH-3 spans 4 UI (±2, rms 0.71) — not the "4–8 UI" the
  refusal message used to claim; the message now carries the measured
  numbers.  The shipped SSPLL/SPLL DTCs cover 1.02–1.60 UI (Wu'19 sits at
  1.02), so MASH-2 saturates every one of them; supporting it means a DTC
  of ≥ 2 UI (one more bit at the same LSB, or a coarser LSB with the
  quantization penalty that implies) *and* a bipolar target mapping in both
  engines (today's `(1 + r)/fout − range/2` assumes r ∈ [−1, 0]).  The
  benefit is a residue with 2nd-order shaping instead of the MASH-1 tones
  the `dsm-tonal` register pins (4.4–9.3 dB); the cost is the DTC range and
  its INL over twice the span.  Not implemented: no benchmark preset needs
  it (Markulić and Wu are both MASH-1 designs), and doing it without a
  paper to anchor the DTC assumptions would be a model change nothing
  measures.
- **`lock_time_s is None` does not mean unlocked.**  The detector thresholds
  are tuned for the design point; off-plan loops converge in fact while it
  stays silent.  NotLockedError requires None *and* tail frequency error
  > fref/1000.  ILCM/MDLL are exempt (no detector).
- **`n_crossings` counted alias images** until 2026-08-27: stock SSPLL
  reported 15, ADPLL 6, all crossings above fref/2 where a sampled response
  is periodic.  `loop_metrics(gol, f_limit=fref/2)` now; the
  conditional-stability boundary is only meaningful since this fix.
- **flicker-floor cannot fire in practice** below ~1.6M-cycle records: the
  3×RBW clip always sits above max(fref/n, fref/65536) until then.  Kept in
  the registry for long GUI runs; exempted, with this reason, from the
  sweep's boundary-coverage test.
- **The jitter headline pair was apples-to-oranges** whenever int_band
  reached past 0.45·fref (sim clipped, model full-band; 8.64 vs 100 MHz at
  fref=19.2M).  postprocess now emits a note; compare_domains returns a
  same-band pair.  This mismatch is also how sspll_frac's −6.8 dB hid from
  the ±35% scalar jitter test for its whole life.

- **A grid built from one preset inherits that preset's blind spots**
  (2026-11-11, issue #76 from fmcw_radar).  Every TDC-ADPLL point derived
  from the preset then named `adpll_100m_10g`, which is fractional (FCW
  100.503 -- hence its name since 2026-12, `adpll_100m_10p05g`), and a
  fractional FCW dithers the TDC.  So the integer-N dead zone -- the loop parked inside
  one TDC bin, simulate() up to ~20 dB over analyze() in band -- had no
  point that could see it.  Now `tdc-dead-zone` (predicate in
  core/boundaries.py, note in ADPLL.analyze), with `adpll-intn` (stock at
  integer N, 0.20 bin, flagged but within 0.6 dB) and `adpll-intn-tdc-x4`
  (0.05 bin, pinned 13.91 dB).  The flag is conservative on purpose: dither
  in bins does not predict the size (the DCO's step per code word does too),
  so it marks where the white-quantization model is unsupported.
  Correction 2026-11-18 (issue #80): the note and the boundary said a chirp
  or two-point modulation dithers the TDC.  It sweeps it, which is not the
  same: the sweep repeats every ramp, so under 0.5 bin the quantization
  error follows the ramp.  On #80's loop (12.2 ps, 5.5 codes per DCO
  period, 1 ps jitter = 0.09 bin) the band-averaged PSD still matches
  analyze() (within 1.5 dB 0.3-10 MHz, -2.4..-3.4 at 100 kHz), but the
  part common to 16 ramps is 3.2-8.4 dB under the total instead of 12;
  at 6.5 ps (0.53 bin) it is back to -11..-13.  The 5 ps TDC (13 codes)
  at 0.22 bin is mostly random already, so the 0.5-bin threshold is
  conservative here too.  Not a cross-domain boundary, because the level
  agrees: a simulate() note (`tdc_modulation_repeats`), pinned by
  tests/test_adpll_tdc_ramp.py.  For a radar that integrates over ramps
  this is the quantity that matters, and no PSD comparison can see it.
- **The lock check read every sawtooth chirp as unlocked** (found with
  #80): it compared the tail mean of freq_out with fout, modulation
  included, so a ramp whose last 5000 cycles sit on its upper half read
  hundreds of MHz off.  Both engines that take mod_freq put mod_freq[n]
  into freq_out[n], so `ferr_signed` now subtracts it sample for sample.
  GMSK never showed it: its mean deviation is about zero.
- **Subtractive TDC dither** (#80 part 2, 2026-11-18): `TDCConfig.dither_lsb`
  / `dither_gain_error`.  A pseudo-random k LSB moves the sampling instant
  and is subtracted digitally; its own SeedSequence stream, applied with
  noise=False too; off is bit-identical to main (480 000 samples, checked
  against a worktree that really imported main).  Measured on #80's loop:
  ramp common part -10.3..-14.3 dB at 1 LSB (random -12), level within
  0.8 dB; CW integer-N band mean +16.8..+17.1 -> +2.4..+2.9 (1 LSB), -1.2..-1.55
  (2), -0.2..-0.8 (3).
  - **Integer LSB is not enough, and why.** The whitening theorem needs
    equal steps; at 5.46 codes per DCO period the bin at the DCO edge is
    0.46 LSB, and integer N parks right there.  With exactly 5 codes per
    period 1 LSB reads -0.46..+0.02.  So fmcw's request (skip the notes for
    an integer width) would have hidden +2.9 dB; the dither's RMS (0.29 bin
    per LSB) counts in `tdc_dither_rms_s` instead, and 2 LSB clears both
    notes.
  - **The modulation residual has a second half I first missed.** Under a
    deviation dev the TDC's codes-per-period normalisation is off by
    dev/fout; the error is (dev/fout)(m - u), m the edges the dither
    crossed, u the in-period position.  With u sweeping, variance
    dev^2 (sigma_d^2 + T^2/12).  I first wrote sigma_d^2 only (and told #80
    -34 dB); the T^2/12 part dominates narrow dither (19 ps vs 3.5 ps at
    1 LSB), so it is -19.5 dB.  Checked: constant offset on a fractional
    FCW -0.83..+0.23 dB, ramp -0.4..+0.5 dB once the deviation is
    Hann-weighted (a centred Hann keeps 0.24 of a sawtooth's mean-square).
    With the phase parked (integer FCW + constant offset) it under-reads,
    up to 4.4 dB at 0.9 period of dither.
  - `tdc_dither_gain` (eps*k*t_res left over) within 0.42 dB at 59-80 %.
  - The field-sensitivity gate perturbs a 0-valued float to 1e-3 and
    counts a refusal as checked: dither_gain_error alone was refused, so it
    "passed" without acting.  It now gets dither_lsb as a partner; whether
    eps itself acts is pinned by the gain-term test.
- **`tdc.jitter_rms_s` was simulate()-only** until the same issue: analyze()
  had no term, and the field-sensitivity gate passed it because it accepts
  a change in either domain.  `tdc_jitter` is now a sampled white term,
  2 sigma^2/fref on tdc_quant's path; with the jitter dominant and a
  fractional FCW the domains agree to +0.2..+0.6 dB (seeds 1-3, 200k).
- **Open, simulate() side: integer-N parks the TDC at its range edge and
  clips TDC jitter.**  The kernel takes the cycle count before adding TDC
  jitter and clamps the measured interval at 0, so jitter that should wrap
  to the previous DCO edge is cut.  With jitter dominant: integer-N reads
  5-6 dB under analyze(), frac 0.5 (at the edge half the time) about 3 dB,
  frac 0.37 within 1 dB.  Whether "input-referred" jitter should wrap like
  reference jitter (as jit_ref does) is a modelling decision not yet taken.
  Resolved 2026-11-12: it wraps.  The field is documented as input-referred,
  so it now shifts the TDC sampling instant exactly as `jit_ref` does, count
  and fraction together; the random draw order is unchanged.  Jitter
  dominant, all three patterns now read +0.3..+0.7 dB (seeds 1-3), and the
  dead-zone table is monotone (+3.7 at 0.26 bin, +0.8 at 0.41, within 0.9 dB
  from 0.5 bin up).  Only configurations with TDC jitter > 0 change; no
  preset has any.
  Confirmed independently 2026-11-12 (fmcw_radar, closing #76 on
  `5564c64`, their own loop, CW integer-N, 30/100/300 kHz): `tdc_jitter`
  equals the term they had added to 1 +- 2e-16; simulate - analyze is
  +5.5/+5.9/+10.9 dB at 1 ps (0.22 bin, flagged), +0.1/+0.9/+1.6 at 2 ps
  (0.41 bin, flagged), within 1.7 dB at 5 ps, where the issue had read
  +4.0 dB at 3-10 MHz -- mostly the clipping, not the missing term.  Their
  ramp runs stay within 0.7 dB, unchanged by the wrap.  The 1 ps row is
  the dead zone the note warns about, consistent with our +7.0 dB at 0.21
  bin.  They pick up both fixes only when polar_tx re-vendors `adpll.py`
  (still at `d7be4712`; polar_tx's open item, not ours).
- **TDC gain error** (dial audit TDCGE, 2026-12-10): analyze() did not read
  `tdc.gain_error` at all.  The TDC counts true LSBs, the loop divides by
  the nominal codes per period, so the detector is
  `m(phi) = phi - A*frac(phi)`, `A = ge/(1+ge)`.  Fractional channel:
  - Lines: a sawtooth one period long, input-referred `-ge*u*Tosc`, through
    a loop whose gain is the detector's *slope* 1/(1+ge).  Six strongest
    lines within 0.4 dB of the phase record's FFT for |ge| <= 0.1 on three
    fractions; stock +0.05 is -32.3 dBc at 600 kHz in both domains.  Sums
    coherently with `inl_sin` (one Fourier series).
  - Noise: gain 1, not 1/(1+ge) -- the period wraps restore it
    (E[wrap|delta] = A*delta) -- plus a sampled white wrap error of variance
    `A^2 E|delta|`, `E|delta| = sigma sqrt(2/pi)`, sigma solved
    self-consistently (`tdc_gain_wrap`).  Between the lines, 1M cycles:
    total within 0.8 dB at |ge| <= 0.1 on two budgets.  The term itself is
    good to about a factor 1.5 (0.2-0.8 dB low on the stock budget, 0.3-0.7
    high with a quiet reference); at |ge| = 0.2 the total is 3-5 dB off.
  - `jitter_fs` stays noise-only (library convention), so analyze 124.6 fs
    against simulate 601.7 fs is *not* a disagreement: the table's lines are
    589.6 fs, 602.6 together.  The note quotes the lines' fs.
    *Correction 2026-12-23 (#94):* 124.6 fs counted the plateau's image
    past fref/2.  The output's noise is 109.0 fs; with the lines 599.9
    against 600.4 measured (400k cycles).  See adpll-continuous-time.md.
  - Integer channel: not modelled (step in the detector at the lock point;
    +0.05 reads +6.2 dB, -0.05 under 1 dB).  Note + pinned gap.
  - `simulate(tdc_cal=TdcPeriodCal(...))` takes the 600 kHz line from -32.3
    to -77.2 dBc, so analyze() with a gain error describes the *uncalibrated*
    loop; ex05 now zeroes it in its "calibrated model", as it did Kdco.
  - **I first scaled the loop gain by 1/(1+ge) for everything.**  It fitted
    the spurs and left 1-12 dB of broadband excess; a "kick noise at the
    scaled gain" patch over-corrected.  The split above (slope for what is a
    function of u, unit gain for what averages over u) is what the numbers
    forced.
  - **Correction (2026-12-11), mine: the sawtooth series stopped at 16
    harmonics.**  That is `tdc_inl_spur_table`'s default, right for an INL
    sine; a sawtooth falls as 1/k, and where the low harmonics fold out of
    band the strongest in-band line is a high one.  Found measuring PR B on
    polar_tx's loops before asking them to take it: LTE-20 (fref 122.88 MHz,
    frac 445/512) has k = 23 at 1.2 MHz, -55.7 dBc, second strongest and not
    in the table; noise + lines read 423.6 fs against 489.7.  The stock
    channel (0.503) hid it, and so did my "other fraction" test: at 0.37 the
    true strongest line is k = 27 at 1 MHz (-55.8), and the test had pinned
    k = 8 (-56.5) as the worst.  Now 1024 harmonics on a 16384-point grid
    when there is a gain error (INL alone unchanged, bit for bit); analyze()
    lists the 16 strongest and sums the jitter over all.  LTE-20: 495.3
    against 489.7.  Lesson: "three fractions" on one loop was one case.
  - **Open, LTE-20 loop:** lines under -64 dBc read 2-8 dB lower in
    simulate() than predicted (k = 84: -2.0, 107: -2.3, 191: -7.7), and
    k = 8 at 5.76 MHz is 1.4 dB low.  Not the rational channel and not TDC
    quantization (moving off 445/512 and a 5x finer TDC both leave it).
    Unverified guess for the high harmonics: phase error at the TDC smears
    the sawtooth's edge, exp(-(2 pi k sigma)^2/2).  The sum is unaffected
    (1.2 %); the model errs high.
  - **Open, not gain error: a low-denominator channel with a coarse TDC.**
    polar_tx's EDGE loop (fref 26 MHz, fcw 925/13, 27 codes per period):
    simulate() reads 2074 / 1844 / 837 / 1715 fs for t_res 20 ps, 21 ps,
    ge +0.05, ge -0.05 while analyze() says 2103-2109 for all four.  Thirteen
    phase positions against the bin edges; one percent off the channel the
    domains agree (2103 / 2045, and 2106 / 2048 with the gain error).  No
    boundary flags it -- `tdc-dead-zone` is integer-N only.
  - **`compare_domains` cannot see spur lines as modelled**: it compares the
    noise total with a PSD that holds the lines, so the band with the
    600 kHz line reads +19.9 dB (pinned, `adpll-tdc-ge`).  The same is true
    of `tdc.inl_sin` (+8.6 dB for 1 ps, one cycle) and that case raises no
    flag -- open, not changed here.

## Bang-bang loop at low margin (measured 2026-12-11, PR C)

Measured when the bang-bang filter's IIR stages were wired into the time
domain (dial-audit finding IIR; until then `simulate()` ignored them and ran
the stock loop).  `adpll_bb_100m_10p05g`, seed 1.

| `dlf.iir_lambdas` | PM | analyze fs | simulate fs (200k) | worst band (120k) |
|---|---|---|---|---|
| `()` | 82.8 | 153.88 | 140.69 | +3.86 dB |
| `(0.5,)` | 75.0 | 144.21 | 140.41 | +3.96 |
| `(0.1,)` | 42.1 | 144.73 | 156.35 | +3.61 |
| `(0.05,)` | 28.7 | 164.70 | 180.99 | +4.31 |
| `(0.02,)` | 14.6 | 251.97 | 281.83 | +5.80 (4.67 at 200k, 4.19 at 400k) |

All inside `bbpd-linearization` + `dsm-tonal` (6.00 dB), the last one barely.

- **The stage is right; the residual is the linearization.**  export's
  golden engine (a second writing of the loop) and the kernel agree on every
  cycle, and the generated RNM top matches the golden table in iverilog
  (2 stages, 2048 cycles; needs the `frac_word` fix, `cairn/export.md`).
- **The model's peak is too high in frequency at low margin, IIR or not.**
  Thirty log bins, 400k cycles: `(0.02,)` simulated 639 kHz, model 762 kHz
  (+19 %); `(0.1, 0.1)` 1085 against 1295 kHz (+19 %).  With no IIR and the
  margin lowered by rho alone: rho 0.25 (PM 51.7) 1545 against 1843 kHz,
  0.5 (39.0) 2199 against 2624, 1.0 (28.3) 3131 against 4457 (+42 %).  A
  lower peak frequency is a lower loop gain: the self-consistent Kbb is too
  high there.  Unverified guess at why: `_gol_bbpd` adds the detector's own
  jitter to sigma_t unshaped and leaves the reference and divider out, while
  a peaking loop recirculates all of them.  The boundary's statement
  ("over-predicts in-band noise by 2-4 dB") does not describe this.
- **The sweep does not detect an ignored stage.**  With the stages taken out
  of the kernel the `(0.1,)` point reads 5.44 dB and `(0.5,)` 3.90, both
  inside 6.00; only `(0.02,)` goes to 11.28.  A cross-domain grid point
  shows a region is inside its tolerance, not that a field acts.

## Tuning-law non-linearity on the SSPLL and SPLL (measured 2026-12-12, PR D)

analyze() on these two used the nominal `osc.gain`; the engines have always
evaluated the law.  Now both read `arch.base.operating_kvco` (the CPPLL's
own lines, moved): the voltage where the law gives `fout`, and the slope
there.  200k cycles, seed 1:

| loop, nl1 = 0.5 | analyze | PM / UGB | simulate | ratio (stock) |
|---|---|---|---|---|
| spll_100m_8g | 267.08 fs | 59.0 deg / 2301.9 kHz | 251.15 | 0.940 (0.945) |
| sspll_19p2m_4p8g | 180.05 fs | 59.2 deg / 1335.8 kHz | 160.72 | 0.893 (0.883) |

- **The audit's "simulate 196 -> 34203 fs, never reached fout" was not an
  instability.**  The engines started the filter at the *linear* estimate
  `(fout - f0)/gain`; with nl1 = 0.5 that is 0.19 V from the lock voltage,
  the loop slipped from there and the 34203 fs was the slip.  Started at
  `v_for(fout)` it locks.  My first reading of the finding was wrong here.
- Same defect, no non-linearity needed: an **even band bank** (4 bands,
  `band_select=False`) has its centre band half a step off `f0`, and the
  SSPLL/SPLL started 20 MHz off.  0 Hz now.
- **A law that never reaches fout** (nl1 = -0.3 on these presets: the
  quadratic has no real root) makes `v_for` return the linear estimate.
  analyze() says so in a note; all three analog loops.  Not refused: the
  config cannot know fout's band at construction on every path.

## Reference doubler duty error (measured 2026-12-12, PR D)

`ref_doubler_duty_err` displaces alternate reference edges by +/-a,
a = err * Tref.  analyze() carried nothing for it.  The model, CPPLL only
(the field exists nowhere else):

- The disturbance is the sequence a(-1)^n at the PFD: a line at fref/2 and
  at every odd multiple.  Sampled loop: `Lambda = sum_k G_ol((k+1/2) fref)`,
  standing PFD error `D = a / |1 + Lambda|`, line
  `beta = 2 pi fout D * 2 |G_ol(fref/2)|`, dBc = 20 log10(beta/2).  The 2 is
  the sampled charge against the continuous current (AGENTS.md's factor).
- The pump's thermal noise scales with on-time, now `t_reset + D` on
  average: a `cp_doubler` path.  Flicker does not scale and is not added.

| preset, err | model | simulate(fine_oversample=32) |
|---|---|---|
| cppll_19p2m_4p8g, 2e-4 / 2e-3 / 2e-2 | -44.95 / -24.95 / -4.95 | -45.02 / -24.99 / -4.99 |
| cppll_frac_38p4m_6g, 5e-3 | -26.78 | -26.78 |
| bench_dadalt03, 5e-3 | -97.69 | -97.73 |

Jitter at 2 % (common band): model x1.1395, simulate x1.1406.

- **The reference-rate record cannot read this line.**  fref/2 is its
  Nyquist bin: both sidebands land in it (`find_spurs` divided by 2, now by
  4 there -- the audit's "-2.0 dBc" was 3 dB high for that reason alone),
  and so does every odd multiple.  After the fix the reference-rate reading
  is 0.0 / 0.9 / 5.1 dB above the oversampled one on the three loops; the
  engine says so in a note and `attach_fine` removes it once the caller
  oversamples.
- **Fractional-N: not modelled, flagged.**  cppll_frac_38p4m_6g reads
  166.6 -> 177.0 / 226.2 / 463.5 fs at 0.1 / 0.2 / 0.5 % while analyze()
  moves 188.2 -> 193.3.  It is 431.8 fs with the noise off, and it is not
  the LMS and not the pump mismatch: the fref/2 ripple, sampled at the
  DSM-dithered edge instants, folds quantisation residue in band.  Boundary
  `doubler-fracn`, a note, and a pinned gap (8.45 dB at 147-267 kHz).  The
  integer-N point with 2 % is within 1.90 dB (2.08 without the doubler).

## DTC gain error: one rule for both domains (2026-12-12)

`frac.dtc.gain_error_residual` was read by analyze() always and by
simulate() never (it took `dtc_gain_init_error`, default 0, and the LMS
removed whatever it was given).  Now `arch.base.dtc_gain_error`, read from
the configuration alone:

- **a gain LMS adapts** (`frac.dtc_cal` with `mu` or `mu_final` non-zero):
  both domains take the error as removed.  analyze() budgets none;
  simulate() starts the DTC exact, as it starts the loop in lock.
- **no LMS adapts**: both keep it.  analyze() budgets it (white path and the
  spur table); simulate() starts with it, and says so.
- an explicit `dtc_gain_init_error` is a calibration experiment and wins; a
  drift trajectory starts from 0.

Rejected: "simulate() starts from the field even with the LMS on" (moves
every stock run for a transient the LMS then removes) and "`calibration=
False` keeps it" (analyze() cannot see a simulate() option, so the two would
again describe different circuits).

Linear headline of the seven DTC presets, against simulate (200k, seed 1):

| preset | analyze before | after | simulate |
|---|---|---|---|
| sspll_frac_19p2m_4p806g | 287.87 | 155.56 | 137.44 |
| bench_markulic16 frac | 198.96 | 165.92 | 155.24 |
| cppll_frac_38p4m_6g | 188.20 | 180.15 | 164.42 |
| spll_frac_52m_6p253g | 257.97 | 247.72 | 247.77 |
| adpll_bb_100m_10p05g | 153.88 | 141.83 | 140.69 |
| bench_dartizio23 | 59.33 | 58.60 | 85.08 |
| bench_wu19 | 80.85 | 78.69 | 79.80 |

*Correction 2026-12-23 (#94):* the two ADPLL rows' "after" column is now
107.72 and 58.57, and the adpll_bb agreement above (141.83 against 140.69)
was not one: the first counted the plateau's image past fref/2 and the
second a record still settling (124.4 fs from its second half).  The model
reads 13-14 % under the run.  See adpll-continuous-time.md.

No stock simulate() number moves.  Five pinned "dsm-tonal" gaps close
(3.90 / 6.84 / 4.40 / 9.32 / 6.79 -> 2.63 / 1.29 / 1.61 / 1.08 / 1.08).

- **Markulic.**  The benchmark text said the linear model "with its
  conservative 1 % post-cal residual reads as the published worst channel"
  (199 against 198 fs).  That match was the white budget of an error the
  simulated loop did not have.  Now linear +0.7 % and time domain +0.8 %
  over integer-N: both show the paper's claim, neither the worst channel.
- **`mu = 0` alone is not "off"**: every preset gear-shifts to `mu_final`.
  The rule and the audit's `when` use both.
- **A hand-built config with a DTC and no `dtc_cal` now simulates with the
  default 1 %.**  `test_perfect_dtc_nearly_free` read 214 fs until its DTC
  said `gain_error_residual=0`.
- **The spur pages (web, Qt, Android) run without the gain LMS**
  (`guiutil.spur_page_pll`): with it, the page's gain box would move
  nothing.  Before, each poked the field into a preset that kept its LMS,
  so the table and the "measured" spectrum were of different circuits.
- LMS off, error in both: SSPLL lines -51.9 / -58.5 dBc in both domains;
  SPLL -51.6 / -81.3 against -50.9 / -81.6; CPPLL -108.7 against -103.2.
- **Open, bang-bang ADPLL spur table**: LMS off, 1 %: analyze() -104.2 dBc
  at 600 kHz, simulate() -68.9; with no gain error at all -79.7 against
  -114.6.  Not this change (it is there on main); not fixed.
- **Open, exactly rational channel**: Wu at 6.048 GHz is 4/13.  The 4 MHz
  line: model -62.89 dBc, simulate -69.67 (exact DTC, noise-free, 300k);
  -63.7 against -70.89 with 0.2 % in both.  0.0003 off the channel they
  agree within 1.7 dB.  Thirteen codes visited for ever: same family as the
  low-denominator TDC case above.  The clock-profile test pins the model's
  figure and says this; mmw60_trx was quoted -43.7 at x10 on #71.
- **Open, SPLL with no LMS**: +4.39 dB at 42-95 kHz against a 3.5 dB
  allowance -- the 62.4 kHz line, which `compare_domains` reads as noise.
  Not a grid point.

## simulate() is not repeatable on one object (found 2026-12-12, open)

`simulate()` loads the gain calibrator's final state back into
`cfg.frac.dtc_cal` (`load_state`, and `trace` grows).  A second run on the
same PLL object starts converged and past its gear shift:

| preset, 60k cycles, seed 1 | 1st | 2nd | 3rd |
|---|---|---|---|
| adpll_bb_100m_10p05g | 140.11 | 132.21 | 121.44 fs |
| cppll_frac_38p4m_6g | 160.81 | 161.59 | 161.25 |
| sspll_frac_19p2m_4p806g | 136.45 | 135.48 | 135.64 |

A fresh object reproduces the first figure exactly.  All seven DTC presets.
Not changed here -- whether a second run should be a warm start is the
owner's call -- but it had already cost a gate: `test_field_sensitivity`
compared every perturbed (fresh) object with a baseline object it had
already run, so on these presets every simulate-checked field "moved".
`fll_engage` on the four fractional SSPLL/SPLL presets passed that way; so
did `frac.dtc.gain_error_residual` on five of seven once it went inert
under the LMS.  The baseline is built fresh now, and
`test_a_second_run_on_one_object_is_not_the_first` records the behaviour.

## Temperature in the two domains (measured 2026-12-21, PR E)

One temperature per analog loop, held by the detector's block
(`cp.temp_k`, new; `sampler.temp_k`), default 290 K.  It scales the pump's
default current noise, gm noise, kT/C and the filter resistors.  Before:
the CPPLL had none; on the sampling loops the linear kT/C source and the
resistor were built at the default while the engine's kT/C draw followed
the field.

| spll_100m_8g, sampler.temp_k | 290 K | 398 K | 1160 K | 2900 K |
|---|---|---|---|---|
| analyze(), before | 207.61 | 212.79 | 246.24 | 309.35 fs |
| analyze(), now | 207.61 | 238.96 | 394.62 | 617.24 |
| simulate(), 200k, seed 1 | 196.17 | 225.30 | 370.34 | 578.18 |

Ratio now 1.058 .. 1.068 across a decade; kT/C is 178 of 208 fs there, so
this was the dominant term of the loop at the wrong temperature.

**Open, finding LFNOISE: no engine draws filter-resistor noise.**  Every
declared source off, analyze() keeps 50.9 fs (CPPLL) / 49.7 fs (SSPLL) of
4kTR and simulate() reads 0.0005 / 0.00002 fs.  Same thing seen through
temperature, SSPLL x10: analyze() 152.39 -> 218.02, simulate() 134.60 ->
142.19 -- which is kT/C and gm alone, to the digit.  Stock: 2-5 % of rms
jitter, 0.63 dB in the worst bin, under the sweep's band.  So a hot corner
now moves the linear row's resistors and a run at that corner does not.
**Open, finding R3NOISE:** SSPLL/SPLL analyze() has `lf_r2` and no `lf_r3`
(17.5 fs and 9.3 fs by the CPPLL's own path).  Neither fixed in PR E: the
first changes every analog run, the second nine linear headlines.
**Both closed 2026-12-22** -- next section.  The table above is the
pre-fix one; its rows are re-measured there.  R3's "17.5 fs and 9.3 fs" was
right for R3 and wrong as a forecast of the totals: evaluated exactly, R2's
own term falls by almost what R3 adds.

## Filter resistors: one description for both domains (2026-12-22)

`LoopFilter` owns the source.  `resistor_inputs()` says how each resistor's
EMF (4kTR one-sided, in series with it) enters the state equations;
`resistor_tf()` is the exact EMF -> vctrl transfer analyze() uses on all
three analog loops; `resistor_phase()` is the open-loop VCO phase the same
EMFs integrate to, cumulative per cycle, which simulate() adds to the
oscillator's (`osc_noise`).  No kernel changed.  **Convention: a continuous
source**, two-sided intensity 2kTR in the time domain -- nothing samples it,
so the factor-of-2 question of AGENTS.md does not arise.

| stock | analyze() before -> now | `lf_r2` | `lf_r3` | simulate(), 200k, seed 1 |
|---|---|---|---|---|
| cppll_19p2m_4p8g | 258.30 -> 257.15 fs | 47.73 -> 42.09 | 17.80 -> 15.08 | 235.35 -> 240.33 |
| sspll_19p2m_4p8g | 152.39 -> 152.43 | 49.68 -> 47.09 | none -> 16.16 | 134.60 -> 140.02 |
| spll_100m_8g | 207.61 -> 207.65 | 23.68 -> 22.43 | none -> 8.61 | 196.17 -> 198.27 |

The old linear paths took R2's noise at node 1 of a filter with no R3-C3
(13 % high on the CPPLL) and R3's as if node 1 were a short.  Other analog
presets: analyze() -1.3 .. +1.9 fs (Gao +1.9: large R3), simulate() +0.2 ..
+4.7 %.  SSPLL at 10x temperature: 152.43 -> 218.28 and 140.02 -> 185.16
(the run was 134.60 -> 142.19).  Benchmark table re-run (ex10/ex14).

What was checked, and what "agree" means here:

- No loop: one-step covariance against a brute-force augmented matrix
  exponential (1e-15), equilibrium = kT(1/C - 1/Ctot) (fluctuation-
  dissipation: checks 2kTR and the input matrix at once), spectrum of the
  generated phase against `resistor_tf` with every image folded (2 %).
- Through the loop, **against the oscillator's own noise in the same
  engine**: resistors only, run/model 1.12 / 0.74 / 1.05 (CPPLL / SSPLL /
  SPLL); oscillator only 1.10 / 0.75 / 1.05.  Not "run == model": that fails
  for reasons older than the fix, registered as SSREC and VHOLD below.
- Draws: the resistors have their own generator (`[seed, RESISTOR_STREAM]`);
  with the source silenced 22 of 22 runs are bit-identical to the tree
  before.

## Three engine-level gaps the resistor work exposed (2026-12-22, open)

**Closed the same month by issue #96** -- all three; the section below is
kept as what was found.  Current truth: "The oscillator integrates the
control voltage" at the end of this note.

Found by asking why "resistors only" did not agree; all three are older
than the fix and none is fixed.  Register: `docs/roadmap.md`.

- **SSREC: the SSPLL kernel records a phase one period ahead of its own
  noise.**  It samples, updates the frequency, then advances the *record*
  with the new frequency and the oscillator increment already used:
  record[n] = sampled[n] + 2 pi (f[n] - fout) Tref.  Free for sources at the
  detector; for VCO-phase sources it removes 2 pi f_ugb/fref of them in band
  (-2.90 dB predicted, -2.95 measured; a noise-free tone: -3.04 dB record,
  0.00 dB for the phase rebuilt at the sampling instant).  Stock, five
  SSPLL presets: record 0.910-0.941 of the model, rebuilt 1.004-1.010.
  **This is most of the SSPLL's long-standing 0.89 ratio; the model is
  right.**  Tried in a scratch copy, not applied: advancing the record on
  the frequency the cycle ran at (two lines) gives 0.993-1.009 on the five
  presets, worst band 0.35-0.41 dB (0.73-1.14 now).
- **VHOLD: at fine_oversample = 1 the engines hold the end-of-cycle control
  voltage.**  Loop gain against a VCO integrating the ripple: 0.807 CPPLL,
  0.908 SPLL, 0.67 SSPLL, set by filter time constants vs Tref.  The CT
  model equals the integrating gain to 2e-4, so on CPPLL/SPLL the *run* is
  short of loop gain (+1.93 / +0.91 dB on in-band VCO noise; the hold
  predicts +1.87 / +0.88).  The SSPLL's model holds too: its domains agree
  and both are 0.67.  Invisible in stock comparisons (in band, ref and pump
  dominate and their closed-loop gain is N).
  **Bears on "CT peaking" above:** that conclusion put the CPPLL knee gaps
  on the continuous-time model.  At the stock point, below 3.2 MHz, the CT
  model is the one that matches an integrating VCO and the run follows the
  hold.  The knee points themselves (x1.6, x1.9, pm45) have not been
  re-examined.  Their pins moved toward the model with this change -- 5.26
  -> 4.33, 6.54 -> 5.58, 3.90 -> 2.57 dB, worst band still above the
  bandwidth with the run below the model.  Both sides moved (the model's
  resistor terms became exact, the run gained the source); which accounts
  for the dB was not separated.
- **FINEDIV: fine-record jitter with noise on is several times the
  cycle-rate record's** (oscillator only, CPPLL 81.6 -> 487.3 fs at 4x,
  SSPLL 56.1 -> 856.6), all of it below 100 kHz and none of it ripple (0.24
  fs with noise off).  Cause: the record integrates all M sub-samples, the
  divider edge / sampled phase still advance on the last one.  Tried in a
  scratch copy, not applied: advanced on the mean (three lines a kernel),
  the CPPLL reads 73.2 fs oscillator-only and 256.4 stock at 4x -- the
  model's 74.5 and 257.2, so the fine record would also be the way out of
  VHOLD -- and the SSPLL 41.2 / 149.6, still carrying SSREC.  SPLL not
  tried.  The note on that number says "ripple".

Pitfall (contains: pitfall): **a single-source comparison finds what the
stock one cannot.**  The stock presets are reference- and pump-dominated in
band, so the sweep's 2-3 dB band never saw a 20 % loop-gain error or a
record 3 dB low on VCO noise.  Turn sources off one at a time.

## Free-running error on the ILCM and MDLL (measured 2026-12-21, PR E)

Rule, both domains: the error is `osc.f0 - fout + f_free_error`, and what
the locked loop keeps is read from the configuration
(`ILCMConfig.residual_error_hz`, `MDLLConfig.residual_error_hz`).  Before,
analyze() ignored `osc.f0` and took its argument as a residual whatever
the tracking loop did -- same name, other meaning than simulate()'s.

| case (60k cycles, seed 1) | analyze() spur | simulate() |
|---|---|---|
| ILCM, FTL on, f0 -3 % (-360 MHz, 4.8x lock range) | none + note | 11744 slips, parks +1 kHz, -89.5 dBc |
| ILCM, FTL off, f0 -36 MHz | -16.83 dBc (was none) | -15.9 dBc, 0 slips |
| ILCM, FTL off, f0 -3 % | +3.17, "cannot hold lock" | 60000 slips |
| ILCM, FTL on, detector offset 1 ps | -42.85 (was none) | parks -1.799 MHz, -41.9 |
| same + timing_cal | none | parks +4 kHz, -97.9 |
| MDLL, tuning on, f0 -2 MHz | none + note (+20 LSB) | word +19.7 |
| MDLL, tune_ki_lsb = 0, f0 -2 MHz | -37.50 (was none) | -36.6 |
| MDLL, word railed at +10 of +20 LSB | -43.52 | parks -1 MHz, -42.6 |

- The FTL residual is `-beta * fout * fref * t_offset` (-1.8 MHz for 1 ps).
- Analytic sits 0.9 dB under the measured line in every row: the known
  offset of `injection_spur_dbc` (seed 2, M = 4: +0.93 dB).
- Both models' detectors keep their sign past the realignment bound, so
  the tracking loop always gets there; a real mux or FD may not.  The note
  says "out of lock until then", nothing about silicon.
- Not modelled in analyze(): the FTL's own bang-bang step (112.4 vs
  108.9 fs with it off) and timing_cal's (120.6 fs).

## Where the numbers live

Boundary table + pinned gaps: docs/roadmap.md (generated).  Per-preset
stock bounds: docs/index.html §8 (now includes MDLL and the sspll_frac
row).  Contract prose: CONTRIBUTING.md "cross-domain test" bullet.


## The oscillator integrates the control voltage (issue #96, 2026-12-22)

Closes SSREC, VHOLD and FINEDIV in one change, because they were one
defect seen three ways: the kernels carried more than one frequency per
period (end-of-period value for the loop and `freq_out`, the value just set
for the SSPLL record, every sub-sample for the fine record).

**What the engines do now.**  Phase advances on the *period mean* of the
control voltage.  `LoopFilter.cm` is the row that integrates the free
response; `lf_pulse` returns the mean of the step it just took and
`lf_drive_fine` the mean of each sub-interval (`cphi1 = (e^z-1)/z`,
`cphi2 = (e^z-1-z)/z^2`; for a mode with |w|t >= 0.5 the integral is taken
from the state itself, `(x(T) - x(0) - b Q)/w`, which is exact and costs
nothing).  One frequency `fm` per period serves the divider edge / sampled
phase, the record, the FLL count and `freq_out` -- **`freq_out[n]` is the
mean over a period, not the value at its end.**  The SSPLL record is taken
at the top of the iteration: `phase_err[n+1] - phase_err[n] = 2 pi
(freq_out[n] - fout) Tref + the oscillator's own step`.

**What the models do now.**  `SSPLL.analyze()` and `design_sspll_filter`
use `LoopFilter.charge_mean_tf_z(f, pulse_width)` (charge -> mean over the
cycle); `SPLL.analyze()` multiplies its open loop by
`pulse_response(f, pulse_width)`.  The CPPLL's continuous-time gain already
equalled the integrating one to 2e-4 and is unchanged.

**Measured** (seed 1; before -> after):

- Eleven analog presets, 200k cycles, same-band run/model 0.900-1.039 ->
  0.989-1.010; worst band up to 2.06 dB -> at most 0.72 dB.
- Sweep (120k): cppll-fref-x0.5 3.87 -> 1.01, ugb-x1.6 4.33 -> 1.11,
  ugb-x1.9 5.58 -> 1.42, pm45 2.57 -> 0.60, fine-m8 2.78 -> 0.21,
  spll-fref-x0.5 2.08 -> 0.38.  Out of `CROSS_DOMAIN_GAPS` (12 -> 6 entries);
  held under 1.8 dB by `test_points_the_held_control_voltage_had_opened`.
- Linear numbers that moved are the sampling loops': sspll_19p2m 152.43 ->
  167.52 fs (crossover 0.87 -> 1.24 MHz, PM 68.4 -> 60.8 deg: the old
  transfer was 0.67 of the loop gain), sspll_frac 155.60 -> 171.97,
  spll_100m 207.65 -> 208.05, Gao 140.67 -> 139.80 (its synthesis now lands
  on the fref/20 it asks for: 2728 -> 2762 kHz).
- One source at a time, run/model: resistors 1.12 / 0.74 / 1.05 -> 1.01 /
  1.00 / 1.00; oscillator 1.10 / 0.75 / 1.05 -> 1.03 / 1.01 / 1.01.
- Benchmarks, time domain: Gao 124 -> 137, Markulic 154 -> 165 and 155 ->
  167, Wu 82 -> 79, Da Dalt 254 -> 256; each within 3 fs of its linear column.

**What is left, each measured:**

- *A phase read once per edge is aliased.*  Oscillator only, the
  reference-rate record sits 1/sinc^2(f/fref) over the continuous model:
  +0.18 / +0.92 / +2.32 dB at fref/8, fref/4, 0.4 fref (predicted 0.22 /
  0.91 / 2.42).  Not an error of either domain; it is most of the "+0.5 dB
  in the top band" every oscillator-only comparison shows.
- *The fine record interpolates the oscillator between edges* -- the mirror
  image, sinc^2 short.  Registered: **FINEINTERP** (fine jitter 1-5 % low on
  VCO-phase sources, up to 2 % on a stock total).  Fix sketched in the
  finding (a Brownian bridge on the fine record; no kernel change).
- *CPPLL/SPLL closed loop is continuous-time.*  Exact sampled over
  continuous, stock CPPLL: 0.37 dB at 2 MHz, 1.13 dB at 4 MHz.  Shows as
  the SPLL's fref/4 fractional line reading 1.20 dB over the model (the
  sampled loop says 1.39) while the SSPLL's lines agree to 0.03 dB.  This
  and the aliasing both rise toward fref/4 and were not separated on noise.
- *sspll_frac oscillator-only reads 0.88.*  Not the oscillator: with the DTC
  made ideal it reads 1.014, the integer preset's figure.  It is `dtc_quant`
  budgeted white against a residue that is tonal at frac = 0.2503 --
  dsm-tonal, already declared.
- *The RNM export's golden engines still hold* (`export/rnm_golden.py`,
  `update_impulse` then a held frequency): they are the reference for the
  generated models, which hold too.  Untouched; a decision for the owner.

**Three things that changed meaning, not just value:**

- *FLL hand-off.*  The FLL current's step through R2 is now seen in full
  (the hold showed ~0.31 of it).  Inside the release band the taper is a
  map with gain `Kvco i_fll R2 / fll_release`; above 1 it grows to a
  bang-bang cycle and hands off only if the three-window hysteresis gets
  lucky first.  The four stock sampling presets sat at 1.2-1.6 and
  `sspll_frac` at frac 0.004 never released.  `settling.fll_stability` now
  returns both bounds (slew and step) and the smaller as `i_fll_max_a`;
  presets retuned under it (sspll 0.5 -> 0.3 uA, spll_100m 1.0 -> 0.5,
  spll_frac 1.0 -> 0.75), selector candidates capped at 0.8 of it.  Cost:
  pull-in from 25 MHz 564 -> 934 us (sspll), 108 -> 210 us (spll_100m).
- *Doubler line at the reference rate.*  That bin is the loop at z = -1:
  the edges alternate by `a L/(1+L)`, not the line `2|G(fref/2)| a/(1+L)`.
  Stock CPPLL -23.81 dBc from the run and from that expression, line -24.95
  (oversampled record: 0.01 dB).  The old agreement there (0.07 dB) was the
  hold; on Da Dalt the same bin was 5.3 dB over the line and is now 21 dB
  under it.
- *Lock time on the CPPLL* reads the mean frequency: 28.2 -> 29.2 us.  An
  intermediate state that reported the end-of-period value read 68 us, the
  ripple trough sitting megahertz under the running frequency.

Pitfall (contains: pitfall): **a parameter tuned against a defect looks like
a design margin.**  The FLL currents, the lock-detector notch test and three
test fixtures (FLL gain ~3) all "worked" because the hold hid two thirds of
the proportional step.  When an engine gets more physical, re-derive what
was tuned on it before trusting that the old settings still mean anything.


## The gm pulse starts after the sampling instant (issue #108, 2026-12-24)

**What was wrong.**  Both domains started the gm pulse at the sample, except
one: with a kickback configured, the oversampled engine laid the pulse out
behind it.  On `spll_100m_8g`, `kick_q_c = 1e-24` C with `kick_delay_s =
4.3 ns` moved the noiseless transient by 2.1 % of its peak at
`fine_oversample = 8`, by 0.0 % at the reference rate, and left
`analyze()` at PM 68.5 deg.  Three descriptions of `kick_delay_s` also
disagreed (form label: "kickback delay from the sampling instant"; the
dataclass comment and the code: how long *before* the pulse it lands).

**What it is now.**  One start time, `SamplerConfig.pulse_start_s() =
max(pulse_delay_s, kick lead)`, kick lead = `max(kick_delay_s, 0.1
pulse_width)` with a kickback and 0 without.  Layout in the period: wait,
kickback, gap, pulse.  `kick_delay_s` keeps the engine's meaning -- the
kickback's lead over the pulse (owner's decision; the issue proposed
counting it from the sample, which would have changed every existing
kickback run and spur prediction).  `0 < pulse_delay_s < lead` is refused,
and so is a pulse that ends after the period, by the config and again by
`analyze()` / `simulate()`.

- `SPLL.analyze()`: open loop times `exp(-s T0)` (it is the continuous-time
  loop).  `SSPLL.analyze()`: `charge_mean_tf_z(f, tau, t0)`, exact; with
  `r = T - t0`, `beta = e^{w(r-tau)} phi1(w tau)`,
  `g = (r^2 phi2(wr) - (r-tau)^2 phi2(w(r-tau))) / (tau T)`.
- Reference-rate engine: one exact step `[wait, pulse]` through
  `lf_drive_fine` when the start is > 0, `lf_pulse` as before when it is 0.
  Oversampled engine: `pd_segments` leads with the wait.

**Measured.**

- Zero delay: 8 sampling presets x (analyze, reference rate, fine 8) hash
  identical to main, compiled and interpreted; kickback fine runs too.
  What moved is a kickback config's `analyze()` and reference-rate run
  (1 fC / 300 ps on spll_100m: PM 68.4858 -> 68.3305, 208.05 -> 208.35 fs).
- The issue's case: 2.1685 % in all of: `pulse_delay_s` or the kickback
  route, reference rate or fine 8; PM 66.2632 either way.
- `SSPLL.analyze()` against a sum over images (no shared code): 5e-7 for
  delays from 0 to half a period.  Each engine's own open loop (two
  noiseless runs, detector gain scaled 5 %): SSPLL within 4e-5 of that sum,
  SPLL within 8e-4 and 0.03 deg, at 0.3 / 1 / 2.5 x UGB.
- **Margin.**  SPLL model: exactly `360 f_ugb T0` (1 ns = 0.518 deg).  The
  SSPLL's sampled loop loses 0.61-0.87 of that (1 ns: 0.272 of 0.448 deg on
  sspll_19p2m, 0.635 of 0.994 on Gao, 0.414 of 0.504 on Markulic).  The
  proportional step is finished before the next sample wherever in the
  period the pulse lands; only what integrates over the rest of the period
  sees the delay.  So "PM falls by 2 pi f_ugb T0" is the continuous-time
  figure, an upper bound here.
- With noise (200k, same seed): the delay moves the model by 2.1 dB around
  the crossover (SSPLL, 0.6 T) / 0.8 dB (SPLL, 0.9 T) and the run/model
  distance by at most 0.07 / 0.03 dB.

**What is left, each measured:**

- *A seam at zero delay on the reference-rate engine.*  `lf_pulse` treats a
  pulse under 2 % of the period as an impulse at its start; the delayed
  step does not.  The smallest delay moves the run by 2.3e-4 (sspll_19p2m)
  / 7.8e-4 (Gao) of the transient -- the distance fine 8 already sat from
  it.  Kept so no stock number moved; `test_zero_delay_keeps_the_step_it_had`.
  **Correction, 2026-12-26: gone.**  `lf_pulse` lost the branch; the same
  two numbers are now 3.5e-9 / 7.8e-9, and a delay moves the run in
  proportion to itself.  See "One filter step per period, loop by loop".
- *The SPLL's top band depends on the delay.*  12-25 MHz run over model:
  +0.38 dB at zero delay, 0.00 at 0.3 T, +0.50 at 0.9 T.  The sampled
  reading against a continuous model (already listed above); the aliased
  sum's size depends on where in the period the charge lands.
- *Exports carry neither the delay nor the kickback*; the report and the
  README now say so when the start is not 0.  `design_sspll_filter` /
  `design_spll_filter` and the synthesis pages do not know the delay.
- The reference-rate record still leaves the kickback's charge out (as
  before); it has the kickback's delay now.

Pitfall (contains: pitfall): **an excitation that enters behind the element
you are changing is not common to the two runs.**  Reading a loop as the
ratio of two transients assumes one free response.  The stock pedestal
steps into the detector at t = 0, through the very delay being varied, and
the first ratio said the SPLL engine's delay was 10-17 % off.  With the
pedestal at 0 it is 8e-4.  Zero every other excitation, or measure the
loop by scaling a gain inside one configuration.

## The reference's close-in slope (issue #97, 2026-12-22)

`ref_pn_slope` [dB/dec], default 10, on all six architectures:
`S = floor * (1 + (fc/f)^(slope/10))`.  The corner stays where the two
asymptotes cross (3.01 dB over the floor at any slope), so changing the
slope pivots the spectrum about `ref_pn_fc`.  Both domains take the source
from `arch.base.reference_source(c)`; twelve call sites built it by hand
before.  Slope 10 is the old expression in the old bits: all eighteen
presets, every analyze() contribution and a 20k-cycle record, identical to
the commit before, compiled and interpreted.

- **How the two domains were compared.**  Two runs of one seed that differ
  in the slope alone; the difference of their spectra against the
  difference of the model's reference rows.  Every other source draws the
  same numbers and drops out, so the reference path is read alone -- on
  loops whose *other* sources the two domains read differently (MDLL
  oscillator, bang-bang gain) a comparison of totals fails for reasons
  that are not the slope's.  -165 dBc/Hz, corner fref/64, 60k cycles,
  lowest band: within 0.55 dB at 20 dB/dec, 0.8 dB at 30, all seven loops.
- **Totals agree too once the record reaches the band:** sspll, 30 dB/dec,
  1M cycles, 1 kHz..8.64 MHz: 244.7 fs run, 246.2 fs model.
- **A short run leaves the steep part out.**  analyze() integrates from
  the band's lower edge, a run from its first resolved offset
  (`fs / (0.75 n / 8)`).  At 30 dB/dec on sspll: 247.9 fs model, 182.2 fs
  from 100k cycles (starts at 2 kHz), 252.3 fs from 205k.  postprocess now
  says so -- only when the slope is over 10, so no existing run's notes
  changed -- and names the cycle count that reaches the edge.  The
  high-end twin of this note already existed; the low end had none because
  with a flicker reference nothing is there.
- **ILCMWRAP** came out of the first comparison (ILCM at 30 dB/dec, +12 to
  +17 dB).  Scaling the reference down made it vanish at a threshold (peak
  phase pi), which ruled out the estimator; wrapping about the injection in
  a scratch copy removed it.  Registered, not fixed -- see
  `cairn/dial-audit.md`.

Pitfall (contains: pitfall): **two outputs that both crashed are
identical.**  The first bit-for-bit comparison against main printed
IDENTICAL: the script raised the same AttributeError in both trees and
`diff` compared two tracebacks.  Count the lines before believing a diff
(18 presets, 18 lines), and make the comparison script fail loudly.

## A tabulated oscillator: `OscConfig.pn_table` (issue #107 second half, 2026-12-24)

**What it is.**  `osc.pn_table = ((offset_hz, l_dbchz), ...)`, L(f) in
dBc/Hz.  When set it is the oscillator's free-running noise in `analyze()`
and in `simulate()` on the CPPLL, SPLL, SSPLL, ILCM and MDLL, and the four
Leeson fields are not read (bit for bit, both domains; both say so in a
note).  `OscConfig.phase_source(name)` is what the architectures call now;
`leeson()` refuses with a table set.  Accepted shapes: pairs, two columns
(what `fit.load_pn_csv` returns, three points or more), a flat run (what a
form box parses to).  The field keeps what it was given;
`table_points()` / `table_points_pairs()` read it as sorted pairs.

**Three decisions taken without the owner's word** (asked twice, no answer;
flagged in the PR):

> Update 2026-12-25: the owner accepted all three when merging #111 (main
> `2699caa`).  They are decisions now, not open questions; ADPLL support
> for a table would be new work, not a pending answer.

1. *The ADPLL refuses a table* -- at construction, and again in `analyze()`
   and `simulate()`.  Its sampled-DCO model (`SampledOscillator`,
   `HeldOscillatorImages`) is written on `k2`, `f_1f3`, `floor`.  Without the
   two later guards `simulate()` ran on the table while `analyze()` stopped
   inside `leeson()`.
2. *The Leeson boxes stay on the form* with a table set; the note says they
   are unread.  No form hides a box on another box's value.
3. *How a table continues outside its range* (next paragraph).  The issue
   asked for "end slopes"; the top end is not a slope.

**Outside the table.**  Below: the least-squares line of the points within
half a decade of the first (three at least), slope held to [-40, 0]
dB/decade.  Above: those points are fitted with `F + W (f_hi/f)^2`, and the
table continues as that floor and walk through its last point.  A line was
tried first and is wrong on a knee: over the last half decade of a Leeson
curve ending a third of the way onto its floor it reads -9.0 dB/decade where
the curve's own slope is -4.0.  Continued, it is 1.4-3.8 dB under the curve
a decade on; used to split the last point into walk and floor, it puts 2.2x
too much into the walk and the record comes out +1.0 dB at fref/2.  With the
fit: 0.25 dB out to 1 GHz, floor found within 0.3 dB, on three presets.
When the fit leaves no floor (still falling at >= 20 dB/decade) the line is
used; flat stays flat.  0.5 dB of scatter moves the top slope by under 2
dB/decade in 90 % of 400 draws.

**analyze().**  A table sampled from the preset's own triple, oscillator
term against the triple's: +0.0064 dB worst at 20 points/decade, +0.029 at
10, +0.11 at 5 (a chord of a convex curve: always above).  Jitter +0.001 %
to +0.011 % at 20/decade.  Nothing else in the budget moves.

**simulate(): the record carries images.**  `colored.TablePhaseNoiseGen`
synthesizes increments with `S_rec(f) 4 sin^2(pi f/fs)`, where `S_rec = S +
sum_k R(|f - k fs|)`, `R = max(S - floor, 0)`: the walk's images folded in,
the floor held to one band -- what `OscPhaseNoiseGen` does for the triple
by construction.  For a Leeson table this equals `SampledOscillator.psd`
within 0.05 dB wherever the table stops (100 MHz, 1 GHz, 10 GHz).

- The first generator folded nothing (reasoning: "a table has no walk/floor
  split").  The four PLLs hid it -- CPPLL top band +1.63 dB against the
  triple's +2.25 -- and **the MDLL found it**: 253.5 fs on a table of its
  own triple against 280.8.  An MDLL's jitter is what the ring accumulates
  in one period, `int S 4 sin^2(pi f/fref) df` over all f, and 23 % of that
  is above fref/2 for white FM.  Now 280.9.
- A +10 dB hump at 0.03 fref, one seed both sides: what it adds to the
  record is what it adds to `analyze()` within 0.15 dB per octave (two
  seeds, four loops), 0.2 % in the jitter ratio.  The ILCM is compared at
  the reference rate: its default 4x record includes what the oscillator
  does between injections, and that is not `analyze()`'s figure for the
  triple either (+3 dB on `pn_dbchz`: 1.0121 in the run, 1.0060 in the
  model, 1.0059 at `fine_oversample=1`).  Not new, not fixed here.
- The whole record is one synthesis (to `TABLE_BLOCK` = 2^24 cycles), so
  the table is in it down to fref/n.  The triple's flicker is drawn 65536
  at a time; a table is therefore *not* under the flicker-floor boundary or
  its note, and `flicker_corner_hz` / `_has_flicker` ignore the dead
  corner.  Drawn in pieces of 2^15 instead, the band under fref/65536
  read 15.0 dB low (whole: -0.46 dB on its 12 bins, the five bands above
  within 0.06 dB) -- which is what a record longer than 2^24 says in its
  note.

**Periphery.**  Corner axis `pn_db` shifts the table (+3.000 dB on the
oscillator's term; applied to the triple alone it would have left a
tabulated oscillator at nominal in every corner).  `export()` warns that the
files carry no table and leaves out the README's flicker figure, which is
the triple with and without its corner.  Config files store pairs; a file
from before the field loads with no table (the triple it holds is still the
oscillator).  The export co-simulation runs one more row on five loops and
it passes for the old reason: the golden run is noiseless.

**Pitfalls (contains: pitfall).**

- **`np.allclose` has an absolute tolerance of 1e-8.**  PSDs here are
  1e-17 rad^2/Hz; the test of the image sum's tail passed with the tail
  deleted.  Mutation 2 of 33 came back green; `atol=0`.
- **A scripted insertion landed in the wrong function and the tests could
  not tell.**  "First `c = self.cfg` after `def simulate`" was in
  `_ref_jitter`.  simulate() did refuse, by accident of call order.  Seen
  only because the mutation script found its pattern twice.
- **`__post_init__` writes nothing, and a test walks the source for it.**
  The first version stored the table normalised (`self.pn_table = ...`),
  with a comment explaining why that one write was safe.
  `test_post_init_is_a_pure_validator_everywhere` failed in the full run:
  `_revalidate` re-runs every `__post_init__` on each form edit.  The
  config validates and the readers normalise; no exception was carved.
  Found by the full suite only -- none of the files run while iterating
  holds that invariant.
- **The unusable-value traceback on the web workbench was old.**  Any form
  value the config refuses (`osc.pn_dbchz = abc` on main) ended the page in
  an exception from the simulate column, under a comment saying "the run
  reports it".  A table makes that an everyday event; now one `st.error`
  and the Run buttons disabled.

**Not done.**  The ADPLL (needs `SampledOscillator` / `HeldOscillatorImages`
on a general profile).  A table for the reference (`ref_pn_table`).  The
exported models carry no oscillator phase noise at all, table or triple
(`JIT_WFM_RAD` / `JIT_WPM_RAD` are never set from the config) -- older than
this, now said in the export warning for a table only.  The fit page has no
"use this curve as the table" button: paste it into the form.  FINEINTERP
applies to a table exactly as to the triple.

Held by `tests/test_pn_table.py` (60), the dial audit (`osc.pn_table`: five
rows read in both domains, two refused with a new claim kind, "nowhere"),
and one table test on each front end.

## One filter step per period, loop by loop (2026-12-26)

`lf_pulse` used to decide for every caller that a pulse under 2 % of the
period was an impulse at its start.  The branch is deleted.  What that did
depends on whose pulse it was, and the answer was not the one the note
above ("a seam at zero delay") had prepared for.

**Sampling loops (SSPLL, SPLL): one gm pulse IS the waveform.**  Taking it
at its width makes the reference-rate run the oversampled run read once.

| | before | after |
|---|---|---|
| pull-in, reference rate against fine 8 (five SSPLLs) | 2.1e-4 to 9.7e-4 | 7e-12 to 5.5e-9 here; 5e-12 to 1.5e-9 from 200 kHz off on three library stacks (see the pitfall on bounds) |
| same seed with noise, plain against fine 8 | 0.10 fs / 0.25 fs (Gao) | 3e-7 fs / 2e-7 fs |
| a 1 fs delay moves the run by | 2.3e-4 / 7.8e-4 | 3.5e-9 / 7.8e-9 |

Stock jitter (65k, seed 3): sspll_19p2m 167.989 -> 168.002 fs, sspll_frac
171.221 -> 171.204, Gao 137.891 -> 137.942, Markulic 167.425 -> 167.480 /
168.505 -> 168.561: 0.008 % to 0.037 %.  The three SPLLs' pulses are over
2 % of the period, never took the branch, and are bit-identical.
`analyze()` moved nowhere, and the run did not move toward it
(sspll_19p2m, 200k: 157.121 -> 157.141 fs against 154.920): the gap closed
is between the two engines, not between the two domains.

**Charge pump: neither one-pulse picture is the waveform, so it keeps what
it had.**  The pump conducts one source for |dt|, then both for t_reset
(`cp_segments`).  Measured on cppll_19p2m_4p8g against the oversampled
branch read at the edges:

| | impulse at the start (kept) | one pulse of \|dt\| + t_reset | the waveform, once |
|---|---|---|---|
| pull-in transient | 1.44e-3 | 1.15e-3 | 2.1e-8 |
| fref/2 at the edges, doubler 2e-3 | -23.809 dBc | -23.856 | -23.825 (fine: -23.825) |
| jitter with noise | 257.82835 fs | 257.86989 | 257.82847 |

Deleting the branch for the CPPLL as well would have moved its numbers by
1.6e-4 to 2.7e-4 from one approximation to another.  The choice is now
written in `arch/cppll.py` (`lf_impulse` below 2 % of the period, the wide
pulse above), spelled so the step is bit-identical: all three CPPLL presets
hash the same as main, compiled and interpreted.

**What is left, each measured:**

- *The CPPLL's reference-rate step is not its oversampled step.*  The fix
  is known -- `cp_segments` through `lf_drive_fine` with m = 1 gives 2e-8 /
  4e-13 / 6e-10 on the three presets and moves Da Dalt's edge reading under
  a doubler from -118.96 to -112.91 dBc (model -112.44) -- and costs ten
  times the step in interpreted mode (0.40 -> 4.0 s per 65k cycles;
  compiled 0.03 -> 0.06).  Not done; `test_the_charge_pump_keeps_its_impulse_near_lock`
  holds the three distances.
  **Done the same day, without that cost -- see "The charge pump takes its
  waveform at the reference rate" below.**  The test named here is gone;
  the figures in this bullet and the table above are the "before".
- *Interpreted cost of the exact pulse.*  SSPLL reference-rate runs take
  2.3x as long without numba (0.37 -> 0.89 s per 65k); compiled is
  unchanged within timing noise.  A sampling loop's width and delay are
  fixed for a run, so the whole step could be two precomputed real matrices
  -- as cheap as the impulse was, and cheaper than the SPLL's step is today.
  **Done the same day -- see "A fixed pulse makes a step that is built
  once" below.**
- *Digits of a very narrow pulse.*  `(e^{wt} - 1) / w` above |wt| = 1e-8
  cancels.  Against 50-digit arithmetic, widths from 1e-9 of the step up: a
  millivolt step is within 5e-14 everywhere; a ~1 V step is up to 2.3e-11
  off at widths of 1e-6 to 1e-4 of the period.
  **Correction, 2026-12-26: "5e-14 everywhere" is wrong.**  That grid went
  from 1e-9 straight to 1e-6.  In between, just above the |wt| = 1e-8
  switch to the series, `lf_pulse` is off by up to 1.3e-9 V per volt the
  pulse moves the output (1.3e-12 for a millivolt step).  The sampling
  loops no longer use it; see below.
- The exported RNM models still take the impulse (manifest text corrected).

Pitfalls (contains: pitfall):

- **A shared kernel's shortcut is a different approximation for each
  caller.**  The seam was measured on the sampling loops and the deletion
  recommended from that.  The CPPLL called the same kernel with a width
  (|dt| + t_reset) that had never mattered while the shortcut swallowed it;
  one failing test (`test_reference_rate_reading_on_the_stock_loop`, 0.051
  dB against a 0.05 tolerance) was the only thing that said so.  It was
  not re-pinned; the oversampled engine read at the edges settled which
  side was wrong.
- **Two tests compared the shortcut with itself.**
  `test_pulse_and_impulse_agree_for_a_narrow_pulse` held "rel 1e-6" on a
  difference that was exactly 0, and `test_mean_over_a_step_is_exact`
  checked widths under 2 % against the approximation instead of the pulse.
  Both now check the pulse: it is an impulse half its width late, to 4e-11.
- **The compiled cache hid the edit, again.**  The first compiled re-run
  after deleting the branch returned every hash unchanged; the interpreted
  one moved seven.  `find src -name "*.nbi" -o -name "*.nbc" | xargs rm -f`
  (`cairn/compiled-kernels.md`).  A before/after measurement needs the
  cache cleared between the two, or it measures nothing.
- **A bound set on one machine's rounding.**  The first version of
  `test_a_sampling_loop_takes_the_oversampled_step_read_once` pulled in
  from 2 kHz off and asked for 1e-7 on 1e-11..6e-9 measured here.  CI's
  interpreted leg (Python 3.11, numpy 2.4.6, scipy 1.17.1) read 1.29e-7 on
  the Gao preset and failed; a venv with those versions reproduced it to
  the digit.  2 kHz moves that loop by 9e-4 rad and the two engines round
  their sums apart by ~1e-10 rad, a floor that changes a hundredfold with
  the library build (9e-10 / 1.1e-9 / 1.3e-7 on three stacks) -- not with
  the eigenbasis, whose condition number is 3.3 on all of them.  The test
  was measuring arithmetic.  From 200 kHz off the same eight presets read
  5e-12..2.8e-9 on all three stacks.  Two neighbours had the same disease
  and had not failed yet: the zero-delay ratio (0.989 against a 0.98 bound)
  and the SPLL's with-noise bound (1e-4 set on 5.8e-6; 1.15e-4 on the two
  other stacks).  **A distance that is "zero" has a floor, the floor
  belongs to the excitation and the library build, and one machine's
  reading of it is not a tolerance.**  Measure it on the floor stack and
  the CI stack before pinning.
- **"Closer to the other engine" was first claimed from the wrong
  number.**  Jitter with noise agreed to 5e-7 for the impulse because the
  oversampled branch also puts the noise charge at the start.  The
  noiseless readings are the evidence; they are mixed (table above).

Held by `tests/test_ref_rate_step.py` (17), `test_zero_delay_is_not_a_seam`,
`test_a_narrow_pulse_is_an_impulse_half_its_width_late`,
`test_mean_over_a_step_is_exact` (now every width against the pulse) and
`test_a_fine_run_is_the_same_run` (0.2 fs -> 1e-4 on the SSPLL, 1e-2 on
the SPLLs, whose 6e-6..1.2e-4 is arithmetic).
Eight mutations red.

## A fixed pulse makes a step that is built once (2026-12-26)

A sampling loop's gm pulse starts and ends at the same two instants every
period; only its charge changes.  The filter is linear, so the period is

    x(t+T) = pa x(t) + pb dq        mean = pc . x(t) + pm dq

with four real coefficients fixed for the run.  `LoopFilter.pulse_step(width,
start)` builds them; the kernel `lf_fixed_pulse` applies them.  The SSPLL
and SPLL reference-rate branches call that and nothing else -- no
exponential and no complex arithmetic per period, with or without a
`pulse_delay_s`.  The CPPLL is untouched (its pulse changes width every
period) and all three CPPLL presets are bit-identical.

**The step is the same step.**  On each sampling preset's own filter and
pulse, old kernel and built step against 50-digit arithmetic: both within
1e-15 V of a 0.5 V state (one or two units in the last place).  On the four
test filters the two agree to 2.2e-16 V at every shape except a pulse
1e-6 of the period wide, where the old `(e^{wt} - 1) / w` is 2.8e-14 V off
and the built step, which uses phi1 everywhere, is the one within 1e-15.

**The runs move by rounding, and by how much depends on the loop.**
65k cycles, seed 3, compiled == interpreted throughout:

| | record max \|d\| vs main | jitter, relative |
|---|---|---|
| five SSPLL presets (also at 5 ps delay) | 3e-12 to 2.5e-11 rad | 2e-14 to 3e-12 |
| three SPLL presets (also at 5 ps delay) | 5e-9 to 1.5e-7 rad | 3e-10 to 1.8e-8 |

The SPLLs' larger figure is theirs, not the step's: one unit in the last
place of ONE coefficient (`pa[-1,-1]`) moves an SSPLL record by 2e-12 to
5e-12 rad and an SPLL record by 8e-11 to 1.4e-9.  The SPLL kernel carries
absolute time (`t_div`, up to 6.6e-4 s) into `2 pi fref (t_div - n Tref)`,
so its rounding floor is the ulp of the run's length times the output
frequency.  This is the same sensitivity the with-noise bound met in #112.

**Run time** (65k cycles with noise, whole `simulate()`, best of 6,
old and new trees alternated; the CPPLL's unchanged code read 0.8 to 0.9
of itself in the same session, so +-20 % is timing noise):

| | interpreted | compiled |
|---|---|---|
| eight sampling presets, no delay | 0.90-1.62 s -> 0.39-0.88 s (x1.6 to x2.6) | x1.0 to x1.6 |
| the same, 5 ps delay | 2.2-3.3 s -> 0.39-0.89 s (x3.3 to x6.5) | x1.3 to x2.0 |

sspll_19p2m: 0.90 -> 0.40 s; it was 0.37 before #112 took the impulse
away.  A delay now costs nothing: it used to send the reference-rate
branch through `lf_drive_fine` read once.

**One thing that is not rounding.**  The reference-rate branches spelled
the pulse's current `dq / max(pulse_width, 1e-12)` and so delivered only
part of the charge for a pulse under a picosecond; the oversampled branch
guards at 1e-15.  `pulse_step` has no guard to disagree about (zero width
is its own limit, the impulse at `start`).  No stock pulse is under 150 ps
and `SamplerConfig` has no lower limit, so this only shows for a width
nobody ships.

**The Cython half.**  `packaging/android_wheel.py --host` on Python 3.10
(the phone's version): 34 modules compiled, and all 19 cases above are
bit-identical between the `.so` wheel and the source on that interpreter.
Not built for the NDK and not run on a phone.

Pitfalls (contains: pitfall):

- **"Measured" in a docstring written before the measurement.**  The first
  draft of `tests/test_fixed_pulse.py` said 2e-10, 4e-16, 1e-13 and 2e-16
  in its docstrings; the tests passed.  Measured on three library stacks
  they were 4e-12..2e-10 (moves fifty-fold with the scipy build), 2.2e-16,
  2.8e-14 and 3e-14, and two bounds had 3x and 5x of margin.  Both were
  reset from the spread -- the #112 lesson, applied before CI this time.
- **A grid that skips the bad place.**  `lf_pulse`'s narrow-pulse accuracy
  was recorded as "5e-14 at every width" from widths 1e-9, 1e-6, 1e-4.
  The loss peaks at 1e-8 to 1e-7.  A claim over a range needs a grid that
  covers the range, or it should name the points.
- **A scratch script named like a standard module.**  `timeit.py` in the
  script's own directory shadowed the stdlib's for everything that process
  imported; matplotlib's import of fontTools died on it mid-measurement.

Held by `tests/test_fixed_pulse.py` (114): the step against a matrix
exponential, against the two kernels it replaced, charge conservation, the
zero-width limit against `update_impulse`, a clipped pulse, the engine's
start time, and a call count that fails if a reference-rate period goes
back to evaluating the pulse.  Thirteen mutations red, plus a speed-only
revert that only the call count sees.

## The charge pump takes its waveform at the reference rate (2026-12-26)

The CPPLL's `m_os == 1` branch drives the filter with `cp_segments` -- one
source for |dt|, then both for t_reset, leakage as a bias, the noise charge
as an impulse at the start -- which is what the oversampled branch does.
The reference-rate run is now the oversampled run read once a period, on
all three kinds of loop.  The oversampled branch itself is untouched: twelve
runs (three presets, fine 2 and 8, with and without noise) hash as main,
compiled and interpreted.

| reference rate against the oversampled engine | impulse (before) | now |
|---|---|---|
| pull-in from 200 kHz off, three presets | 3.9e-4 to 6.8e-4 | 4e-11 to 7e-9 |
| pull-in from 20 MHz off | 4.6e-4 to 1.0e-3 | 2e-12 to 2e-10 |
| control-voltage record, 200 kHz | -- | 2e-11 to 2e-9 |
| fref/2 at the edges, doubler 2e-3: 19p2m | -23.809 dBc | -23.8252 (fine: -23.8252) |
| the same on Da Dalt's loop | -126.41 dBc | -120.5845 (fine: -120.5845) |
| same seed with noise, Da Dalt, plain against fine 8 | 0.255 fs | 7e-5 to 1.4e-4 fs |

Distances are fractions of the transient; all read on three library stacks.
Stock jitter (65k, seed 3): 257.82835 -> 257.82851 fs (6e-7),
177.13379 -> 177.13382 (1.6e-7), Da Dalt 249.7490 -> 249.6371 (-4.5e-4,
the 311 MHz loop whose pulse is a tenth of the period).  The sixteen
sampling-loop cases are bit-identical.

**Against the model, not only against the other engine.**  `analyze()`
pictures the edges under a doubler as a L/(1+L) at z = -1 with the charge
as an impulse.  Reference-rate run less that expression, mismatch and
leakage off, at 1, 1/10 and 1/100 of the duty error:

| | impulse / wide pulse (before) | now |
|---|---|---|
| cppll_19p2m (2e-3) | 0.0000 / 0.0000 / 0.0000 dB | -0.0165 / -0.0017 / -0.0002 |
| cppll_frac (5e-3) | 0.0001 / 0.0006 / -0.0008 | -0.0455 / -0.0039 / -0.0013 |
| Da Dalt (5e-3) | -6.50 / -5.72 / -5.64 | -0.4659 / -0.0456 / -0.0045 |

The run meets the model as the error shrinks, in proportion to it: what
separates them is the error pulse's own width (its charge lands half that
late), second order, which a linear model cannot have.  The old impulse
*was* the model's picture, so on the two narrow-pulse presets the stock
reading moved 0.02 / 0.05 dB away from the expression -- toward the
oversampled engine, which reads the same to four decimals.  The wide pulse
Da Dalt's loop used to take never met the model at any size.  With the
stock 2 % mismatch a further 0.09 dB appears whenever the error keeps its
sign (the pump runs on one source, 1 % off nominal); that is in every
engine, before and after.  The fractional-N preset stops at 0.001 dB: its
modulator is in the record and not in the expression.

**How the step is taken (`lf_drive_once`).**  Put the period's whole charge
q at the start; what the waveform changes is one number per mode,
`J = sum a (F(start) - F(end))`, `F(u) = int_0^u (u - s) e^{-lam s} ds`:
`y(T) = e^{lam T}(y + beta q) + beta lam J e^{lam T}`, and the same J in the
mean.  Four things make it cost what the impulse cost:

- *Real modes.*  `sqrt(C) A / sqrt(C)` is symmetric, so `eigh` gives real
  lam and an orthogonal basis; the integrator's eigenvalue (1e-10 out of
  `eigh`) is set to exactly 0.
- *The state stays in mode coordinates for the whole run* (`lf_to_modes`
  before the loop, `lf_from_modes` after), so a step is n multiply-adds,
  not two n x n products.
- *The reset pulse is built once.*  `e^{lam T} F(u + h) = fa + u fb +
  fe e^{lam T} F(u)` with three constants per mode for h = t_reset
  (`LoopFilter.fixed_segment`); the per-period evaluation is one
  polynomial per mode, for the error pulse.
- *One packed table.*  See the pitfall on array arguments.

Against 60-digit arithmetic, on cppll_19p2m's filter, the step is within
2.4e-15 of the largest voltage (`lf_drive_fine`: 1.0e-15, scipy `expm`:
1.7e-15).

**Cost, 65k cycles (noise on / off), old -> new, two sessions:**

| | interpreted | compiled |
|---|---|---|
| cppll_19p2m | 0.415 / 0.351 -> 0.491 / 0.457 s; 0.449 / 0.376 -> 0.548 / 0.506 (x1.2 / x1.3) | x0.91 to x1.36 |
| cppll_frac | 0.695 / 0.632 -> 0.830 / 0.754; 0.784 / 0.735 -> 1.084 / 0.855 (x1.2 to x1.4) | x0.89 to x1.16 |
| Da Dalt | 1.376 / 1.325 -> 0.493 / 0.456; 1.516 / 1.522 -> 0.571 / 0.540 (x0.36) | 39.8 / 23.0 -> 27.7 / 12.4 ms (x0.5 to x0.7) |
| untouched SSPLL, same sessions | x0.99 to x1.02 | x0.88 to x1.30 |

**The compiled change on the two narrow-pulse presets is not resolved**: in
three sessions they read anywhere from x0.89 to x1.36 while an SSPLL whose
code did not change read x0.88 to x1.30.  What is resolved is the step
alone, called in a loop: 40 ns against the impulse's 51.  Da Dalt is faster
in both modes because its old step was the wide `lf_pulse` every period.
Going through `lf_drive_fine` at m = 1 instead was measured at x10
interpreted (previous section).

**Not the approximation:** the old branch clipped the pulse at 0.9 T; the
segments are clipped to the period, as in the oversampled branch.  Only a
loop more than 0.9 T - t_reset off sees it.

**The floor two CPPLL runs sit on.**  The kernel carries absolute time, so
any two runs that differ by a rounding drift apart by 4 to 8 units in the
last place of that time, times 2 pi f0 (measured noiseless and with noise
over 140k cycles; it doubles when the time's exponent does).  At 3 ms that
is 1e-3 fs.  It is older than this change -- fine 2 against fine 8 on main
are 9e-4 fs apart at 60k -- and it is why the with-noise test uses Da
Dalt's loop alone: after 60k periods of 52 ns the floor is the size of what
the other two presets had to lose (6e-3 fs).

**What is left:** the exported RNM goldens still take the impulse (the
manifest and module text now say what the Python engine does);
`lf_drive_fine` is not optimised; a filter with modes 117:1 apart in scale
(a 160 GHz third pole beside 680 pF) converts to modes and back 8e-14 off
per volt -- once a run in the engine, every call in `LoopFilter.drive_once`.

Pitfalls (contains: pitfall):

- **A compiled kernel pays per array argument.**  The first version passed
  thirteen one-dimensional arrays: 143 ns a call, against 51 ns for the
  impulse step it replaced.  `inline='always'` gave 126.  One flat array of
  11 numbers per mode, read at literal offsets: 40 ns.  The order is
  `MODE_FIELDS`, and a test checks the kernel reads it in that order.
- **numpy scalars cost three times a Python float in the interpreted
  path.**  `float()` on every array read took the step from 10.3 to 3.2
  microseconds together with the mode coordinates.
- **A distance that will not go to zero may not be the new code's.**  The
  first with-noise comparison read 1e-3 fs and looked like a defect of the
  step.  Logged period by period the two kernels agree to 4e-15 V; the
  distance tracks the last place of absolute time.  Find what a floor
  scales with before chasing it.
- **The reference can be the one that is off.**  On the stiff filter the
  step missed scipy's `expm` by 1.2e-12 to 3.0e-12 (three stacks).  Sixty
  digits: this step 7.8e-14, `lf_drive_fine` 7e-15, `expm` 8e-13.
- **Two separately rounded exponentials lose |lam T| digits.**
  `e^{lam (T - u)} - e^{lam T}(1 + z)` read 2e-14 at z = 0.51 for
  |lam T| = 20 and 8e-14 for 260; `e^{lam T} (expm1(z) - z)` reads 2e-15.
  What remains (1e-16 |lam T|) is `e^{lam T}` arriving as a double.
- **A break-check run on a subset says nothing about the tests left out.**
  Dropping the noise charge from the engine's step came back green: the
  run excluded the slow with-noise test, the only one that sees it.  Re-run
  with it: red.

- **Agreeing with the model can mean sharing its approximation.**
  `test_reference_rate_reading_on_the_stock_loop` held the run to the
  model's edge expression within 0.05 dB, and the impulse engine met it to
  0.004 -- because both took the charge as an impulse.  The better step
  reads 0.021 dB from it.  Scaling the excitation says which kind of gap it
  is: one that shrinks with the signal is the model's linearity; one that
  does not (5.6 dB on Da Dalt's loop) is an error.

Held by `tests/test_pump_once.py` (251) and the charge-pump tests in
`tests/test_ref_rate_step.py` (17).  Twenty-six mutations red, and two of
them again on the model test.
