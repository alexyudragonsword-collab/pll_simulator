# ADPLL: the output's spectrum and the record's are two things

Current truth about what `ADPLL.analyze()` reports, established 2026-12-23
for issue #94 (from polar_tx) with `tests/test_adpll_continuous_time.py`.
`simulate()` did not change: no stock time-domain number moved.

## What was wrong

`analyze()` evaluated the z-domain transfers at whatever offset it was
asked, and reported the result as the output.  A z-domain transfer is the
phase *at the reference instants*: periodic in fref, meaningless past
fref/2.  So `pn_breakdown` carried a copy of the in-band plateau at every
multiple of fref (-115.7 dBc/Hz at 99.9 MHz on the stock loop, where the
DCO alone is -150), and `jitter_fs`, integrated to the 100 MHz the stock
band ends at, counted the first copy: 118.09 fs against 105.60 to fref/2.
It also depended on the grid (two default-grid points fall past fref/2).

## The two readings

| | `pn_breakdown`, `jitter_fs`, `ipn_dbc` | `pn_sampled` (valid to `sampled_fs`/2) |
|---|---|---|
| what | the continuous-time output | phase at the reference instants |
| who sees it | a spectrum analyser, the next block | the detector; `simulate()`'s record |

The kernel holds the DCO frequency for a period (`phi_v += fv*tref`), so the
correction is a straight line between instants.  That is a **frequency
hold**, `FreqResponse.frequency_hold` = sinc^2(f/fref), zero phase -- not a
ZOH (sinc with half a sample of delay), which is what a held *phase* gives.

- Every term that reaches the output through the tuning word (ref,
  tdc_quant, tdc_jitter, tdc_gain_wrap, bbpd_quant, dtc_*, divider,
  dsm_residual, dco_quant): output = its sequence x hold^2.  Pinned to 1e-9.
- The DCO is two paths under one name: directly, `S_dco |1 - hold*H|^2`,
  plus the walk from every *other* multiple of fref that the sampler folded
  and the loop returned, `hold^2 |H|^2 sum_{k!=0} walk(|f - k fref|)`
  (`HeldOscillatorImages`).  White FM in closed form,
  `sinc^2 (1 - sinc^2) k2/f^2`; in band that is a white floor
  `k2 pi^2/(3 fref^2)`, 3.3 x the walk at fref, which the output has and the
  record does not.  Flicker summed over real images (32 a side + tail).
- The record's DCO is `SampledOscillator`: `walk(f')/sinc^2(f'/fref) + floor`
  at the folded offset -- +0.91 dB at fref/4, +3.12 at 0.45 fref over the
  Leeson line.  The floor is not folded: the engine draws it with one band's
  variance (floor*fs/2), so this describes the engine, by choice.
- `DcoQuantPhase` is now the sequence (order 1 flat), no 1/f^2 that blew up
  at multiples of fref.
- What the detector sees uses the record: `tdc_dither_rms_s`, the wrap-noise
  level, the bang-bang linearization (now solved on a fixed grid, so Kbb no
  longer depends on where the caller reads: 3.53747e12 on the stock loop).

## Measured

- Against a loop stepped 32 x inside the period (independent of the engine,
  `tests/test_adpll_continuous_time.py`): 16 windows 0.009-1.999 fref,
  worst 0.14 dB at UGB 4.9 and 13.9 MHz.  Without the hold: +31..+55 dB at
  fref.  Without the images: 0.84 dB in band at the faster loop.
- Stock TDC record minus `pn_sampled` (3 seeds x 400k): -0.29..+0.14 dB from
  0.003 to 0.45 fref.  Record minus output: +3.02 dB at 0.45 fref.
- `compare_domains` top band, stock TDC: 0.39 -> 0.04 dB (it now reads
  `pn_sampled` for a reference-rate record and says so in `model_reading`).

| preset | jitter before | after |
|---|---|---|
| adpll_100m_10p05g | 118.09 | 105.78 |
| adpll_bb_100m_10p05g | 141.83 | 107.72 |
| bench_dartizio23 (band ends below fref/2) | 58.60 | 58.57 |

Correction 2026-12-24, from the v0.9.7 measurement: the first row's "after" is
105.7747 fs, so it rounds to 105.77, not 105.78.  The table above, the LOG
entry of 2026-12-23 and the text of #104 all carry the slip; the release notes
carry the measured figure.

## What the image had been hiding (open, not caused here)

The bang-bang model reads *under* its own run: stock record +3.2 dB over
`pn_sampled` in band, -1.2 dB from fref/10 up; steady-state jitter 123-125 fs
against 108.6 over the record's band.  The old "15 %" tests passed because
`jitter_fs` counted the plateau's image -- two errors of opposite sign.
`test_adpll_bbpd_iir.py` now pins the ratio per IIR setting (1.285 / 1.236 /
1.164) instead of calling it agreement.  This is the registered
`bbpd-linearization` boundary, whose statement says the model
"over-predicts" -- the direction every measurement here contradicts.  Not
reworded in this change.

## `dco_quant` assumes a white dither (open; found 2026-12-23 on polar_tx's loop)

`DcoQuantPhase` takes the EFM1's error as white, 1/12 LSB^2.  It is white
only while the tuning word moves by a good part of an LSB per cycle.  On
polar_tx's LTE-20 loop (fref 122.88 MHz, 60 kHz/LSB, 1 ps TDC; `dco_quant`
is 80-87 % of the budget from 0.2 fref up) and no modulation it is not:
lag-1 correlation 0.49, PSD 2.0-2.8 dB under white above 0.2 fref and
4.4 dB over it in 0.03-0.1 fref.

| bare carrier, 3 seeds | 10 MHz | 20 | 30 | 45 | 55 |
|---|---|---|---|---|---|
| record - `pn_sampled` [dB] | +1.66 | -0.22 | -1.35 | -2.05 | -2.16 |
| held waveform - `pn_breakdown` | +1.61 | -0.34 | -1.55 | -2.50 | -2.96 |

With the measured colour in place of "white" the record is within
0.07-0.17 dB from 0.1 to 0.495 fref: the structure (sequence x |E|^2) is
right, the assumption is not.  Under polar_tx's LTE modulation the word is
busy and both readings hold to 0.8 dB at 30-55 MHz.  With the gain / 8 the
error is white to 0.1 dB.

The formula before #94 carried the same assumption and one sinc^2 more,
and on this loop that sinc^2 happens to look like the colour: it fitted to
0.7 dB.  A coincidence, and the reason nothing flagged this earlier.  The
stock loops could not show it either way: `dco_quant` is 10 dB under the
DCO there.

**Flagged, not fixed (2026-12-23, later; owner: "register the boundary and
give a note first").**  `core.boundaries.dco_quant_not_white`, the note in
`analyze()`, boundary `dco-dither-white`, `tests/test_adpll_dco_dither.py`.

- Predictor: `ADPLL.dco_word_rms_lsb()`, the linear model's word movement
  (1 kHz to fref/2, everything but dco_quant; the DCO's own noise enters as
  its sequence x |H/E|^2).  The engine's word follows it within 4 % from
  0.04 to 0.7 LSB (tdc mode, dither on).
- Calibration, the dither's error recorded from the kernel, worst of six
  bands against white: first-order dither 0.02-0.9 dB at 0.30-0.68 LSB,
  1.6-2.8 dB at 0.15-0.17, 4.2-8.5 dB from 0.08 down -> limit 0.3 LSB.
  Plain rounding 0.1-0.4 dB from 1.2 LSB, 0.9-1.7 dB at 0.6-0.7,
  2.8-15 dB from 0.34 down -> limit 1 LSB (nothing measured between).
- Bang-bang: the predictor fails (2.4-5.1 predicted, 2.0 measured: the word
  is the bang-bang step) and the colour is there at any spread (1.6-7 dB).
  Flagged on share alone.
- Gate: dco_quant a fifth of the budget somewhere above fref/10.  No stock
  preset fires (TDC loop 0.60 LSB; bang-bang shares 5 and 10 %).
- Sweep: `adpll-kdco-x4` (0.15 LSB) flagged and within 0.9 dB;
  `adpll-kdco-x16` (0.04 LSB) pinned at 3.23 dB.  With the measured colour
  in place of white that loop is within 0.1 dB from 0.1 fref up.
- Not done: predicting the colour.  It would need the word's mean fraction
  (channel and DCO centre) and its distribution; the sign of the error
  changes with it.

## Pitfalls

- `np.allclose(a, b, rtol=r)` keeps `atol=1e-8` and `pytest.approx(b, rel=r)`
  keeps `abs=1e-12`.  PSDs are 1e-12..1e-20: both pass anything.  The first
  cut of the new tests passed four broken models that way (found by breaking
  them: 7 of 37 mutations stayed green).  Use a relative-only check.
- "Sampled walk minus the Leeson line" is not the image sum once there is
  flicker: it leaves a 1/f term in band (-120 dBc/Hz at 1 kHz).
- A linearly interpolated record oversampled m x has its own kernel,
  `(x/sin x)^4`, x = pi f/(m fref): 1.6 dB at 1.9 fref for m = 8.  It is the
  check's, not the model's.
- At 200k cycles the bang-bang record's first half is still settling
  (140.69 fs against 124.4 from the second half).  cross-domain.md's table
  quotes the former.

## Not done

- Spur tables stay in the record's convention (no hold applied).
- ILCM's `ref` / `inj_jitter` terms are periodic in fref the same way; both
  stock bands end below fref/2.  Not checked in the time domain.
- `simulate()` still records at the reference instants (FINEINTERP open), so
  the output reading above fref/2 is checked against the stepped loop, not
  against the engine.
- polar_tx's vendored copy predates this.  Re-vendor requested in
  polar_tx#38 (2026-12-23), measured on a copy of their main: `simulate()`
  bit for bit on their six ADPLL presets; their own continuous-time budget
  (`adpll_rxband`, on the old pin) and the new `pn_breakdown` agree to
  0.02 dB at six offsets from 1 to 120 MHz -- two models written apart.
  Left as it is, `adpll_rxband` would apply the hold twice.

## Downstream (2026-12-24)

- polar_tx re-pinned to `59c3adf` (their PR #39, main `bc18640`; polar_tx#38
  closed).  They chose `pn_sampled` for their response engine's synthesized
  noise, which is this note's convention: that engine returns the sequence
  at the update instants.
- They reproduced the bare-carrier table on their own event engine, three
  seeds: record - `pn_sampled` -1.45 / -2.09 / -2.18 dB at 30 / 45 / 55 MHz
  (ours -1.35 / -2.05 / -2.16).
- Told of `dco-dither-white` in a comment on polar_tx#38.  With #105 applied
  to a scratch copy of their main, all six of their ADPLL presets fire the
  note: BLE / EDR 0.289 LSB and 37 % (just under the 0.3 limit), LTE-20
  0.084 LSB and 87 %, EDGE 0.121 LSB and 84 %.  Numbers bit-identical,
  their suite 486 passed / 10 skipped with and without.
- The note does not know about modulation.  Their transmitter is always
  modulated, where they measured the assumption to hold within 0.7 dB, so
  on their presets it reads as "not for a bare carrier".  Whether the flag
  should take a caller's modulation into account is open; nobody asked.
