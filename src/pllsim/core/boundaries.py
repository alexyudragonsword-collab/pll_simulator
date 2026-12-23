"""Where the two domains stop being comparable: the predicates, in one place.

Every function here answers one question of the form "is this operating point
past a structural limit of the time-domain engine or of the linear model?".
They are pure functions on primitives, deliberately: the engines call them to
decide when to append a warning note, and ``pllsim.validation`` wraps the same
functions into the boundary registry the cross-domain sweep asserts against.
One predicate, two consumers -- so the runtime warning and the test contract
cannot drift apart, which is the failure mode that made this module necessary.

The constants are the measured/derived limits themselves.  Change one only
together with the physics that justifies it; the sweep re-measures the
consequences on every CI run.
"""
from __future__ import annotations

#: analyze() for the CPPLL and SPLL is a continuous-time approximation of a
#: sampled loop.  Past UGB = fref/CT_UGB_RATIO the discrete loop's peaking
#: deviates visibly from the s-domain curve (the synthesizer refuses outright
#: at fref/8, synth.py).  The SSPLL and ADPLL use exact z-domain models and
#: are exempt.
CT_UGB_RATIO = 10.0

#: Usable fraction of a sampled record's rate.  Content between 0.45*fs and
#: the Nyquist edge sits in the estimator's roll-off and alias overlap, so
#: spur reporting, jitter integration and PSD comparison all stop here rather
#: than at fs/2 (same constant as arch/base.py's spur filters).
NYQ_FRACTION = 0.45

#: OscPhaseNoiseGen synthesizes 1/f-FM noise in chunks of this many samples
#: (core/colored.py); the sequence decorrelates across refills, so flicker
#: content below fref/FLICKER_CHUNK is not faithfully generated no matter how
#: long the run is.  The other floor is the record itself: nothing below
#: fref/n_settled exists in a finite record (synth_from_psd zeroes DC).
FLICKER_CHUNK = 1 << 16

#: engine.postprocess discards this fraction of the record before the PSD.
SETTLE_FRAC = 0.25


#: An integer-N TDC loop with nothing to dither its TDC parks the phase error
#: inside one bin: the loop cannot see the DCO drift until it crosses a bin
#: edge, and analyze()'s white t_res^2/12 tdc_quant term does not describe
#: that.  The dither that matters is the RMS timing at the TDC input -- its own
#: jitter combined with the loop's phase error, both in seconds -- measured
#: in bins.  Measured 2026-11-12 with the TDC jitter wrapping at the range
#: edge (issue #76's 15 GHz loop and three variants, 400k cycles, seed 3,
#: simulate - analyze averaged over 30-300 kHz): +16.9 / +7.0 / +3.7 /
#: +2.4 / +2.3 / +0.8 dB at 0.08 / 0.21 / 0.26 / 0.47 / 0.33 / 0.41 bins,
#: and -0.3..+0.9 dB at every point from 0.5 bin up.  (Measured the day
#: before, with the jitter still clipped, the jitter rows read up to 4 dB
#: higher below 0.5 bin and up to 10 dB lower above it.)  A frequency ramp or a fractional FCW sweeps the phase
#: across bins and dithers it regardless; analyze() cannot see a ramp, which
#: is why the note it raises says so rather than the predicate.
#: Correction 2026-11-18 (issue #80): a ramp sweeps the phase across bins
#: but does not dither it.  The sweep is deterministic and repeats every
#: modulation period, so below 0.5 bin the quantization error follows the
#: ramp: its PSD level still matches analyze() (band-averaged within ~3 dB),
#: but much of it is identical ramp to ramp and survives coherent
#: integration.  See ``tdc_modulation_repeats``.
#:
#: The threshold flags where the white-quantization assumption is
#: unsupported, not a guaranteed error.  The stock adpll_100m_10p05g moved to
#: integer-N sits at 0.20 bin and measures +0.3 dB (1.6M cycles, every
#: decade 1 kHz-1 MHz within 0.6 dB), while the same loop with a 4x coarser
#: TDC, 0.05 bin, reads +11 to +20 dB.  Dither alone does not predict the
#: size: the DCO's frequency step per code word (20 vs 50 kHz in those two
#: families) sets how fast the parked loop limit-cycles across a bin.  A
#: false warning costs a comparison; a missed 17 dB does not announce itself.
TDC_DITHER_BINS = 0.5


#: analyze()'s dco_quant term takes the error of the DCO word's quantizer as
#: white, 1/12 LSB^2.  It is white while the word itself moves by a good part
#: of an LSB; a word that sits still makes the first-order dither a sawtooth,
#: whose power is at frac(word)*fref and its multiples, and a plain rounder a
#: constant.  Measured 2026-12-23 in the engine, the error recorded straight
#: from the kernel (300k cycles, two seeds, worst band of six from 0.01 to
#: 0.5 fref against white), on the stock TDC loop and on polar_tx's LTE-20
#: loop (fref 122.88 MHz, 60 kHz/LSB) with the DCO step scaled:
#:
#:   first-order dither   0.02-0.9 dB at 0.30 / 0.34 / 0.60 / 0.68 LSB of
#:                        word movement, 1.6-2.8 dB at 0.15 / 0.17,
#:                        4.2-8.5 dB from 0.08 down
#:   plain rounding       0.1-0.4 dB at 1.2 LSB and up, 0.9-1.7 dB at
#:                        0.60 / 0.68, 2.8-15 dB from 0.34 down (nothing
#:                        measured between 0.68 and 1.2)
#:
#: The movement is the linear model's (ADPLL.dco_word_rms_lsb), which the
#: engine's word follows within 4 % from 0.04 to 0.7 LSB with the dither on.
#: With plain rounding and a still word the loop hunts and the word moves
#: 0.3 LSB whatever the model says -- which is the case being flagged.
#:
#: Which way the error goes is not predicted: it follows where the word's
#: fraction sits.  On the LTE-20 loop dco_quant read 4.4 dB over white from
#: 0.03 to 0.1 fref and 2.0-2.8 dB under it above 0.2 fref; with the measured
#: colour in place of "white" the record is within 0.2 dB of the model.
#: A modulation that moves the word restores it (polar_tx's LTE-20 command:
#: within 0.8 dB at 30-55 MHz).
DCO_WORD_LSB = 0.3
DCO_WORD_LSB_ROUNDED = 1.0

#: In dtc_bbpd mode the word's movement does not predict the colour: the
#: bang-bang word takes few values, so the dither's error is not white even
#: at 2 LSB RMS (stock loop 1.6 dB, 5.8 and 7.0 dB with the DCO step x4 and
#: x16; bench_dartizio23 4.4 dB at 0.5 LSB), and the linear figure misses the
#: engine's by up to 2.5x.  So nothing supports the assumption there, and
#: what decides whether it matters is how much of the budget dco_quant is.
#: The same share gates the TDC case: a fifth of the budget with the 4-8 dB
#: of colour above is 1.5-3 dB of the total; a tenth is under 1.2 dB.
DCO_QUANT_SHARE = 0.2


def dco_quant_not_white(mode: str, dither_order: int, word_rms_lsb: float,
                        share: float) -> bool:
    """analyze()'s white dco_quant is unsupported and large enough to show.

    ``word_rms_lsb`` is how far the tuning word moves (its own LSB, RMS) and
    ``share`` the largest part of the reference-rate budget that dco_quant
    is, from fref/10 to fref/2.  A flag, not a size: see ``DCO_WORD_LSB``.
    """
    if share < DCO_QUANT_SHARE:
        return False
    if mode != "tdc":
        return True
    limit = DCO_WORD_LSB if dither_order >= 1 else DCO_WORD_LSB_ROUNDED
    return word_rms_lsb < limit


def tdc_dead_zone(fcw: float, t_res: float, dither_rms_s: float) -> bool:
    """Integer-N TDC loop with less than TDC_DITHER_BINS of RMS dither."""
    return abs(fcw - round(fcw)) < 1e-9 and dither_rms_s < TDC_DITHER_BINS * t_res


def tdc_modulation_repeats(t_res: float, dither_rms_s: float) -> bool:
    """A TDC loop driven by mod_freq with less than TDC_DITHER_BINS of RMS
    dither: the TDC quantization error follows the modulation and repeats
    with it, so it is partly coherent across modulation periods.

    Not a PSD disagreement -- the level matches analyze() -- which is why it
    is a simulate() note and not a cross-domain boundary.  Same threshold as
    the dead zone and the same caveat: it marks where the white-quantization
    picture is unsupported, not a guaranteed effect.
    """
    return dither_rms_s < TDC_DITHER_BINS * t_res


def ct_approx_exceeded(f_ugb: float, fref: float) -> bool:
    """Linear model past its continuous-time validity (CPPLL/SPLL only)."""
    return f_ugb > fref / CT_UGB_RATIO


def jitter_band_clipped(int_band_hi: float, fs: float) -> bool:
    """simulate() integrates jitter only to NYQ_FRACTION*fs; analyze() does
    the full band.  When this is true the two jitter numbers cover different
    bands and must not be compared directly."""
    return int_band_hi > NYQ_FRACTION * fs


def flicker_floor_hz(fref: float, n_cycles: int) -> float:
    """Lowest offset at which synthesized flicker content is trustworthy."""
    n_settled = max(1, int(n_cycles * (1.0 - SETTLE_FRAC)))
    return max(fref / n_settled, fref / FLICKER_CHUNK)


#: A loop counts as never having reached fout when the mean output frequency
#: over the last LOCK_TAIL_CYCLES sits more than LOCK_FERR_FRACTION*fref away.
#: Measured separation: a truly unlocked or railed loop wanders 1e5..1e9 Hz
#: off, a converged one sits within a few hundred (fref/1000 = 19..250 kHz).
#: Shared by postprocess's runtime note and compare_domains' refusal.
LOCK_FERR_FRACTION = 1e-3
LOCK_TAIL_CYCLES = 5000


def ferr_signed(freq_out, fout: float, mod_freq=None) -> float:
    """mean of the record's tail - fout in Hz, modulation taken out.

    The tail is the last LOCK_TAIL_CYCLES samples, capped at a quarter of the
    record: a 4000-cycle run that started 5 MHz off and converged to 829 Hz
    read "never reached fout" when the tail was the whole record, transient
    included.

    ``mod_freq`` (two-point modulation, Hz, same fref grid) is subtracted
    sample for sample first: both engines that take it put mod_freq[n] into
    freq_out[n] through the direct point.  Without that, a sawtooth chirp
    whose last 5000 cycles sit on the upper half of the ramp read as a loop
    hundreds of MHz off target (issue #80).
    """
    import numpy as np
    f = np.asarray(freq_out, dtype=float)
    if mod_freq is not None:
        m = np.asarray(mod_freq, dtype=float)
        k = min(f.size, m.size)
        f = f.copy()
        f[:k] = f[:k] - m[:k]
    n = f.size
    n_tail = max(1, min(LOCK_TAIL_CYCLES, n // 4))
    return float(np.mean(f[-n_tail:])) - float(fout)


def tail_frequency_error(freq_out, fout: float, mod_freq=None) -> float:
    """|ferr_signed|: how far the settled output sits from fout, in Hz."""
    return abs(ferr_signed(freq_out, fout, mod_freq))


def never_locked(ferr_hz: float, fref: float) -> bool:
    """The output never settled at the configured fout: unlocked, railed
    against a tuning range, or pulled elsewhere.  Every number downstream
    then describes that state, not the design."""
    return ferr_hz > LOCK_FERR_FRACTION * fref


#: Control-voltage travel beyond which no single varactor band is credible.
#: 28-65 nm supplies are 0.9-1.2 V and 180 nm is 1.8 V, so a law that has to
#: move further than this from its free-running point describes an
#: oscillator nobody can build -- the coarse band bank (OscConfig n_bands /
#: band_step_hz) is the physical answer.  Only meaningful when OscConfig sets
#: no v_min/v_max: with a range the law rails and `never_locked` says so.
#: The stock presets sit at 0.6-1.0 V; the GUIs' default -100 MHz hop on a
#: 60 MHz/V oscillator travels 1.67 V, which is why the presets stay
#: unbounded and this is a note rather than a refusal.
TUNING_SWING_V = 1.5


def tuning_law_railed(v_needed: float, v_min, v_max) -> bool:
    """The voltage fout needs lies outside the configured range: the varactor
    rails there, the loop never reaches fout, and the linear model is being
    evaluated at a point the loop cannot occupy."""
    if v_min is not None and v_needed < v_min:
        return True
    return v_max is not None and v_needed > v_max


def tuning_swing_exceeded(v_needed: float, v_min, v_max) -> bool:
    """No range is set and fout needs more than TUNING_SWING_V of travel from
    f0: the unbounded law follows it, a real oscillator would not."""
    if v_min is not None or v_max is not None:
        return False
    return abs(v_needed) > TUNING_SWING_V


#: analyze() treats a TDC gain error to first order: a sawtooth spur family
#: through the detector's slope and a wrap-noise term at unit gain.  Checked
#: against simulate() between the spur lines (adpll_100m_10p05g, three noise
#: budgets, both signs, 1M cycles): within 0.7 dB up to |ge| = 0.1 (one point
#: 1.1), 3-5 dB off at 0.2 where the wraps of the now-large deterministic
#: sawtooth stop being rare events.
TDC_GAIN_ERROR_LINEAR = 0.1


def tdc_gain_error_beyond_model(fcw: float, gain_error: float) -> bool:
    """A TDC gain error analyze() cannot describe: larger than the first-
    order range, or any at all on an integer channel -- there the phase does
    not sweep the period, the loop locks on the wrap itself, and the gain
    error is a step in the detector at the lock point."""
    if gain_error == 0.0:
        return False
    return abs(fcw - round(fcw)) < 1e-9 or abs(gain_error) > TDC_GAIN_ERROR_LINEAR


def free_error_out_of_lock(f_free_error: float, lock_range_hz: float) -> bool:
    """An injection-locked or edge-replacing multiplier asked to absorb a
    free-running error beyond its realignment bound (ILCM: beta*fref/2;
    MDLL, the beta = 1 limit: fref/2).  The per-cycle phase drift then
    exceeds what one realignment removes and the locked-loop spur formula
    stops describing anything."""
    return abs(f_free_error) > lock_range_hz


def conditionally_stable(n_crossings: int) -> bool:
    """More than one gain crossover: phase margin read at one crossing does
    not describe the loop, and the linear jitter integral spans a region
    where the loop is not small-signal stable."""
    return n_crossings != 1
