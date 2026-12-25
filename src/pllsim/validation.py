"""Cross-domain validation: one comparator, one boundary registry.

The project's core contract is that every architecture's linear model and
time-domain engine agree band-averaged within a stated tolerance.  Until this
module existed, the comparison lived as five hand-copied 12-line blocks in
the test files -- five places for the same bug, and no way for a GUI, a sweep
or a script to ask "how far apart are the domains *here*?".

:func:`compare_domains` is that question as a function.  It is deliberately
opinionated about the things the inline copies silently got away with:

* the comparison band is clipped to where both estimates mean something
  (above ~3 resolution bins, below ``NYQ_FRACTION`` of the record rate), and
  every clip is *recorded* in ``clip_reasons`` rather than applied silently;
* bins with too few points land in ``skipped`` instead of vanishing;
* the jitter figures it returns are integrated over the **same band** for
  both domains -- unlike the headline ``ar.jitter_fs`` / ``sim.jitter_fs``
  pair, whose bands differ whenever ``int_band`` reaches past what a record
  sampled at fref can show.

The :data:`BOUNDARIES` registry is the machine-readable list of capability
limits.  Each entry wraps a predicate from :mod:`pllsim.core.boundaries`
(the same functions the engines use to emit runtime warning notes) plus the
one-sentence statement of the limit and the tolerance allowance the sweep
grants when the flag is active.  The cross-domain sweep asserts against these
flags: an out-of-tolerance point with no active flag is a model defect, not
a boundary -- that contract is what keeps the documented limits honest.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from .core.boundaries import (
    NYQ_FRACTION,
    conditionally_stable,
    ct_approx_exceeded,
    dco_quant_not_white,
    flicker_floor_hz,
    jitter_band_clipped,
    tdc_dead_zone,
    tuning_law_railed,
    tuning_swing_exceeded,
)
from .core.jitter import rms_jitter_fs

#: Minimum PSD points per bin for the bin mean to be worth comparing.
MIN_POINTS = 3

#: The comparison band starts no lower than this many resolution bins above
#: DC -- below that the Welch estimate is dominated by leakage and detrending.
K_RBW = 3.0


class NotLockedError(ValueError):
    """The simulated loop never locked at this operating point.

    Comparing an unlocked run against a lock-assumed linear model measures
    nothing: the calibration sweep saw +25..48 dB "deviations" on off-plan
    fractional configs that were simply loops wandering unlocked.  Every
    loop architecture's engine has a lock detector and reports
    ``lock_time_s``; ``None`` there means it never fired.  ILCM/MDLL are
    injection-locked per cycle and have no detector -- they are exempt.
    """


@dataclass(frozen=True)
class BandDeviation:
    """One log-spaced bin of the comparison."""

    f_lo: float
    f_hi: float
    n_points: int
    err_db: float
    """10*log10(mean_sim / mean_model) of linear power; NaN when skipped."""


@dataclass(frozen=True)
class DomainComparison:
    """Everything one cross-domain comparison produced, nothing hidden."""

    bands: list[BandDeviation]
    skipped: list[BandDeviation]
    band_used: tuple[float, float]
    clip_reasons: list[str]
    jitter_sim_fs: float
    jitter_model_fs: float
    """Both integrated over ``band_used`` -- the same band, so the pair is
    comparable, unlike the headline result fields whose bands can differ."""
    flags: frozenset[str]
    notes: list[str]
    psd_source: str
    model_reading: str = "output"
    """Which of the model's spectra the record was compared with: ``output``
    (``pn_breakdown``) or ``sampled`` (``pn_sampled``, the phase at the
    sampling instants -- used when the record is one taken at that rate and
    the model tells the two apart; see :func:`_model_total`)."""

    @property
    def worst_db(self) -> float:
        """Largest absolute band deviation; +inf if nothing was comparable."""
        if not self.bands:
            return math.inf
        return max(abs(b.err_db) for b in self.bands)


@dataclass(frozen=True)
class BoundaryContext:
    """What a boundary predicate may look at."""

    pll: Any
    ar: Any
    sim: Any
    band: tuple[float, float]
    n_cycles: int


@dataclass(frozen=True)
class Boundary:
    """One capability limit: predicate, statement, and tolerance allowance.

    ``extra_db`` is how much beyond the architecture's base tolerance the
    sweep accepts while this flag is active.  It is the *same number* the
    documentation quotes for the limit -- set from sweep calibration
    measurements, never from optimism.  0.0 means "flagged for information;
    no widening measured or granted yet".
    """

    code: str
    statement: str
    applies: Callable[[BoundaryContext], bool]
    extra_db: float = 0.0


def _is_ct_arch(pll: Any) -> bool:
    # By name, not import: validation must stay importable from arch code
    # without a cycle.  SSPLL/ADPLL use exact discrete models and are exempt.
    return type(pll).__name__ in ("CPPLL", "SPLL")


def _has_v_law(pll: Any) -> bool:
    # the three analog loops evaluate OscConfig's control-voltage law; the
    # ADPLL/MDLL tune by a digital word and the ILCM in Hz
    return type(pll).__name__ in ("CPPLL", "SSPLL", "SPLL")


def _tuning_flag(pll: Any) -> bool:
    osc = pll.cfg.osc
    v = osc.v_for(pll.cfg.fout)
    return tuning_law_railed(v, osc.v_min, osc.v_max) or \
        tuning_swing_exceeded(v, osc.v_min, osc.v_max)


def _has_flicker(pll: Any) -> bool:
    osc = getattr(pll.cfg, "osc", None)
    # the corner is the triple's: with a table it is not read, and the
    # table's own record has no chunk floor (colored.TABLE_BLOCK)
    return bool(osc is not None and getattr(osc, "pn_table", None) is None
                and getattr(osc, "pn_f1f3", 0.0) > 0.0)


BOUNDARIES: tuple[Boundary, ...] = (
    Boundary(
        code="ct-approx",
        statement=(
            "CPPLL/SPLL analyze() is a continuous-time approximation; past "
            "UGB > fref/10 the sampled loop reads above it toward fref/4 "
            "(1.7 dB in the top comparison band at fref/9.6), and the time "
            "domain is the reference in that region."),
        applies=lambda c: _is_ct_arch(c.pll) and ct_approx_exceeded(
            c.ar.loop.f_ugb, c.pll.cfg.fref),
        # No widening: the deepest flagged loops the synthesizer will build
        # (it refuses past fref/8) read 1.72 dB (CPPLL, fref/9.6) and 1.12 dB
        # (SPLL, fref/9.5), inside their 2.5 and 2.0 dB bases.  This stood at
        # 5.5 for a measured 7.25 dB until 2026-12-22; 5.5 of that was the
        # engine holding the control voltage through each period, not the
        # model.  Two things rise toward fref/4 and neither is measured apart
        # from the other here: the exact sampled closed loop over the
        # continuous one (stock CPPLL: 0.37 dB at 2 MHz, 1.13 dB at 4 MHz),
        # and the aliasing of a phase read once per edge, 1/sinc^2(f/fref)
        # on the oscillator's own noise (0.91 dB at fref/4; measured to
        # 0.1 dB on oscillator-only runs).
        extra_db=0.0,
    ),
    Boundary(
        code="jitter-band-clip",
        statement=(
            "simulate() integrates jitter only to 0.45*fref (a reference-"
            "edge record shows nothing above it); analyze() integrates the "
            "full int_band.  The two headline jitter numbers cover "
            "different bands whenever int_band reaches past 0.45*fref."),
        applies=lambda c: jitter_band_clipped(
            c.pll.cfg.int_band[1], c.sim.fs),
    ),
    Boundary(
        code="flicker-floor",
        statement=(
            "Synthesized flicker is only faithful above "
            "max(fref/n_settled, fref/65536); a comparison band starting "
            "below that floor compares the model against noise the run "
            "never generated."),
        applies=lambda c: _has_flicker(c.pll) and c.band[0] < flicker_floor_hz(
            c.pll.cfg.fref, c.n_cycles),
    ),
    Boundary(
        code="tuning-swing",
        statement=(
            "The analog loops' control-voltage law is unbounded unless "
            "OscConfig sets v_min/v_max: fout is reached wherever it needs "
            "the varactor to go.  Flagged when fout needs more than "
            "+/-1.5 V of travel from f0 (no single band spans that; the "
            "coarse bank is the physical answer) or, with a range set, lies "
            "outside it (the loop rails and never reaches fout).  The two "
            "domains agree here -- both follow the same law -- so this is a "
            "modelling-range statement, not a comparison tolerance."),
        applies=lambda c: _has_v_law(c.pll) and _tuning_flag(c.pll),
    ),
    Boundary(
        code="conditional-stability",
        statement=(
            "The open loop crosses unity gain more than once; phase margin "
            "at one crossing does not describe the loop and the linear "
            "jitter integral spans a non-small-signal region."),
        applies=lambda c: conditionally_stable(c.ar.loop.n_crossings),
    ),
    Boundary(
        code="bbpd-linearization",
        statement=(
            "The BBPD linear gain is a describing-function approximation; "
            "when the loop is quantization-dominated it over-predicts "
            "in-band noise by 2-4 dB and the time domain is the reference."),
        applies=lambda c: getattr(c.pll.cfg, "mode", "") == "dtc_bbpd",
        extra_db=1.5,     # measured +3.3..3.4 dB at stock vs the 3.0 base
    ),
    Boundary(
        code="dsm-tonal",
        statement=(
            "The linear model budgets the DSM/DTC residual as white noise "
            "(ShapedQuantization); the actual residual is deterministic and "
            "tonal, concentrated at frac-related offsets.  For near-rational "
            "fractions most of that power sits in tones outside (or at the "
            "edge of) the comparison band, so the in-band PSDs legitimately "
            "differ -- the frac_spur table is the deterministic complement "
            "the white budget stands in for."),
        applies=lambda c: getattr(c.pll.cfg, "frac", None) is not None,
        extra_db=1.5,     # spll_frac reads 2.02 vs its 2.0 base (the DTC
                          # code-quantisation line at 62.4 kHz); an
                          # uncorrected gain error on a near-rational
                          # channel (sspll_frac-lms-off, 6.72 dB) is pinned
                          # as a KnownGap instead of widened here.  The
                          # "cppll_frac 3.0 vs 2.5" this once cited was the
                          # gain-residual mismatch, 1.61 since 2026-12
    ),
    Boundary(
        code="tdc-dead-zone",
        statement=(
            "An integer-N TDC loop with under half a TDC bin of RMS dither "
            "at the TDC (its jitter plus the loop's own phase error) parks "
            "inside one bin.  analyze()'s white t_res^2/12 term does not "
            "describe that, and simulate() can read up to ~20 dB more in "
            "band.  How much depends on the loop: the stock loop at integer-"
            "N (0.20 bin) measures +0.3 dB, the same loop with a 4x coarser "
            "TDC (0.05 bin) is pinned below.  A fractional FCW takes the "
            "loop out of it.  A chirp or two-point modulation sweeps the TDC "
            "across bins but does not dither it: under half a bin the "
            "quantization error repeats with the modulation, a simulate() "
            "note rather than a boundary because the PSD level still agrees "
            "(issue #80, correcting this statement's first version).  "
            "Reported from fmcw_radar, issue #76."),
        applies=lambda c: getattr(c.pll.cfg, "mode", "") == "tdc" and tdc_dead_zone(
            c.pll.cfg.fcw, c.pll.cfg.tdc.t_res, c.pll.tdc_dither_rms_s()),
        # 0.0: informational where it fires without an error (the stock loop
        # at integer-N); the large case is a pinned KnownGap, not a widening
    ),
    Boundary(
        code="dco-dither-white",
        statement=(
            "analyze()'s dco_quant takes the error of the DCO word's "
            "quantizer as white.  It is white while the word moves by a "
            "good part of an LSB: with first-order dither, 0.3 LSB RMS "
            "(under 1 dB of colour from there up, 1.6-2.8 dB at 0.15, "
            "4-8.5 dB from 0.08 down); with plain rounding, 1 LSB.  Below "
            "that the dither repeats, its power gathers at the word's "
            "fraction times fref, and dco_quant reads several dB off in "
            "either direction -- 4.4 dB over from 0.03 to 0.1 fref and "
            "2-3 dB under above 0.2 fref on the loop that showed it "
            "(polar_tx's LTE-20, unmodulated; with the measured colour in "
            "place of white the record is within 0.2 dB).  A bang-bang "
            "loop's word takes few values and is not white at any spread "
            "(1.6-7 dB).  Flagged where either holds and dco_quant is a "
            "fifth of the budget or more somewhere above fref/10.  A "
            "modulation that moves the word restores it."),
        applies=lambda c: hasattr(c.pll, "dco_word_rms_lsb") and dco_quant_not_white(
            c.pll.cfg.mode, c.pll.cfg.dco_dither_order,
            c.pll.dco_word_rms_lsb(), c.pll.dco_quant_share()),
        # 0.0: a flag.  The size and the sign follow the word's fraction,
        # which nothing here predicts, so there is no honest widening
    ),
    Boundary(
        code="tdc-gain-error",
        statement=(
            "A TDC gain error left uncalibrated.  On a fractional channel "
            "analyze() models it to first order: a sawtooth one period long "
            "(frac_spur lines; the strongest within 0.4 dB of simulate() "
            "for |ge| <= 0.1 on the stock loop, 1.4 dB on a loop whose in-"
            "band lines are high harmonics) and a wrap-noise term "
            "(tdc_gain_wrap; between "
            "the lines the two domains agree within 0.7 dB up to |ge| = 0.1 "
            "and part by 3-5 dB at 0.2).  This comparison is of noise "
            "against a PSD that also holds those lines, and the lines are in "
            "the spur table, not in the total -- so a band with a line in it "
            "reads high by the line (pinned below at ge = 0.05), which is "
            "the comparison's limit rather than the model's.  On an integer "
            "channel the gain error is a step in the detector at the lock "
            "point: nonlinear, sign-dependent, and not modelled (pinned "
            "below; -0.05 on the same loop reads under 1 dB).  Found by the "
            "dial audit: analyze() did not read the field at all."),
        applies=lambda c: getattr(c.pll.cfg, "mode", "") == "tdc" and bool(
            c.pll.cfg.tdc.gain_error),
        # 0.0: nothing is widened; both regimes are pinned gaps
    ),
    Boundary(
        code="doubler-fracn",
        statement=(
            "A reference-doubler duty error (CPPLL ref_doubler_duty_err) "
            "leaves the VCO a ripple at fref/2.  On an integer-N loop "
            "analyze() carries both of its effects -- the line "
            "(doubler_spur, within 0.1 dB of an oversampled run on three "
            "presets) and the charge pump's longer on-time (cp_doubler, "
            "jitter ratio within 0.2 % up to 2 % duty error).  On a "
            "fractional-N loop the DSM moves every divider edge by its "
            "residue, so that ripple is sampled at dithered instants and the "
            "quantisation residue folds into the band: deterministic, "
            "proportional to the duty error, largest at low offsets, and not "
            "modelled.  cppll_frac_38p4m_6g, 100k cycles: 166.6 fs becomes "
            "177.0 / 226.2 / 463.5 fs at 0.1 / 0.2 / 0.5 %, 431.8 fs of it "
            "with every noise source off, while analyze() moves 188.2 -> "
            "193.3 fs.  The time domain is the reference there; analyze() "
            "says so in a note.  Found by the dial audit: analyze() did not "
            "read the field at all."),
        applies=lambda c: bool(getattr(c.pll.cfg, "ref_doubler_duty_err", 0.0))
        and getattr(c.pll.cfg, "frac", None) is not None,
        # 0.0: nothing is widened; the fractional point is a pinned gap
    ),
)

_BY_CODE = {b.code: b for b in BOUNDARIES}


def boundary(code: str) -> Boundary:
    return _BY_CODE[code]


def active_flags(ctx: BoundaryContext) -> frozenset[str]:
    return frozenset(b.code for b in BOUNDARIES if b.applies(ctx))


# ---------------------------------------------------------------- comparator

def _pick_source(sim: Any, band_hi: float) -> tuple[str, np.ndarray, np.ndarray, float]:
    """Compare against the record the result reports.

    ``SimResult.reported_psd`` answers this, and deferring to it is the whole
    point: the gate has to read what the product shows.  When these were two
    rules the MDLL drew its reference-rate record on every front end and read
    8-11 dB from its own model, while this comparator was handed the
    oversampled record by name in the sweep grid and read 2-3 dB.  Both were
    correct about different things, so neither went red.

    This supersedes an earlier rule that kept the reference-rate record
    unless the requested band reached past it, on the grounds that its
    segment averaging is the variance the historical tolerances were set
    against.  That reasoning still holds for a run with no fine record, which
    is every analog-loop run that did not ask for oversampling, and those are
    unaffected.  Where a fine record exists it is what ``jitter_fs`` was
    integrated from, and comparing against anything else compares against a
    number the result does not report.  ``band_hi`` is kept in the signature
    because callers pass it and a future rule may need it again.
    """
    del band_hi
    return sim.reported_psd()  # type: ignore[no-any-return]


def _model_total(ar: Any, source: str, fs_record: float) -> tuple[str, np.ndarray]:
    """The model's spectrum of the thing the record is a record of.

    A record sampled once per reference period holds the phase at those
    instants.  For most loops that is the output's phase up to fref/2 and
    the question does not arise.  Where the loop is itself a sampled system
    that holds its correction between samples (the ADPLL), the two differ --
    the record has the DCO's folded random walk, the output has the hold --
    and by 0.45 fref the record is 3 dB over the output on the stock loop.
    Comparing it with the output's spectrum reads that as a model error
    (issue #94).  ``ar.pn_sampled`` is the model's reading of such a record.
    """
    sampled = getattr(ar, "pn_sampled", None)
    if (source == "ref" and sampled is not None
            and getattr(ar, "sampled_fs", None) == fs_record):
        return "sampled", sampled["total"]
    return "output", ar.pn_breakdown["total"]


def compare_domains(pll: Any, *, n_cycles: int, seed: int,
                    n_bins: int = 7,
                    band: tuple[float, float] | None = None,
                    psd_source: str = "auto",
                    min_points: int = MIN_POINTS,
                    sim_kwargs: dict[str, Any] | None = None,
                    ) -> DomainComparison:
    """Run both domains at one operating point and measure the distance.

    ``band`` defaults to ``(f_ugb/10, fref/4)`` -- the band the historical
    per-architecture tests used, chosen to sit above the Welch resolution
    floor and below the region where the sampled record rolls off.  The
    default ``n_bins=7`` likewise reproduces those tests' 8-edge binning.
    """
    ar = pll.analyze()
    sim = pll.simulate(n_cycles, seed=seed, **(sim_kwargs or {}))
    fref = float(pll.cfg.fref)
    if (type(pll).__name__ not in ("ILCM", "MDLL")
            and sim.lock_time_s is None):
        # the detector not firing is necessary but not sufficient: its
        # thresholds are tuned for the design point, and off-plan loops can
        # converge in fact while it stays silent (measured: off-plan frac
        # CPPLLs compare at 2-4 dB with lock_time None).  The tail frequency
        # error separates the two -- a truly unlocked loop wanders ~1e5+ Hz
        # off, a converged one sits within a few hundred
        from .core.boundaries import never_locked, tail_frequency_error
        ferr = tail_frequency_error(sim.freq_out, pll.cfg.fout)
        if never_locked(ferr, fref):
            raise NotLockedError(
                f"{type(pll).__name__} never locked in {n_cycles} cycles "
                f"(tail frequency error {ferr:.3g} Hz) — the domains cannot "
                "be compared; the configuration is outside the "
                "architecture's acquisition envelope (or needs far more "
                "cycles)")
    requested = band or (ar.loop.f_ugb / 10.0, fref / 4.0)

    if psd_source == "auto":
        source, f_s, s_s, fs_s = _pick_source(sim, requested[1])
    elif psd_source == "ref":
        if sim.f_psd is None:
            raise ValueError("no reference-rate PSD on this simulation")
        source, f_s, s_s, fs_s = "ref", sim.f_psd, sim.s_phi_psd, float(sim.fs)
    elif psd_source == "fine":
        extra = sim.extra or {}
        if "fine_f" not in extra:
            raise ValueError("no fine record on this simulation")
        source, f_s, s_s, fs_s = ("fine", np.asarray(extra["fine_f"]),
                                  np.asarray(extra["fine_psd"]),
                                  float(extra["fine_fs"]))
    else:
        raise ValueError(f"psd_source must be auto|ref|fine, got {psd_source!r}")

    clip_reasons: list[str] = []
    lo, hi = float(requested[0]), float(requested[1])
    rbw = float(f_s[0])                       # first bin after the DC drop
    if lo < K_RBW * rbw:
        clip_reasons.append(
            f"band start raised {lo:.3g} -> {K_RBW * rbw:.3g} Hz "
            f"({K_RBW:g}x the {rbw:.3g} Hz resolution bin)")
        lo = K_RBW * rbw
    nyq = NYQ_FRACTION * fs_s
    if hi > nyq:
        clip_reasons.append(
            f"band end lowered {hi:.3g} -> {nyq:.3g} Hz "
            f"(0.45x the {fs_s:.3g} Hz record rate)")
        hi = nyq
    if not lo < hi:
        raise ValueError(
            f"empty comparison band after clipping: {lo:.3g}..{hi:.3g} Hz "
            f"({'; '.join(clip_reasons)})")

    m = (f_s > lo) & (f_s < hi)
    fm, sm = f_s[m], s_s[m]
    if fm.size < min_points:
        raise ValueError(
            f"only {fm.size} PSD points in {lo:.3g}..{hi:.3g} Hz -- record "
            f"too short for this band")
    reading, model_total = _model_total(ar, source, fs_s)
    target = np.interp(np.log10(fm), np.log10(ar.f), model_total)

    # edges over the *masked data* endpoints, exactly as the historical
    # tests did -- edges over (lo, hi) would shift bin contents slightly and
    # silently re-baseline every tolerance
    edges = np.logspace(np.log10(fm[0]), np.log10(fm[-1]), n_bins + 1)
    bands: list[BandDeviation] = []
    skipped: list[BandDeviation] = []
    for a, b in zip(edges[:-1], edges[1:], strict=True):
        mm = (fm >= a) & (fm < b)
        n = int(mm.sum())
        if n < min_points:
            skipped.append(BandDeviation(a, b, n, math.nan))
            continue
        err = 10.0 * math.log10(float(np.mean(sm[mm]) / np.mean(target[mm])))
        bands.append(BandDeviation(a, b, n, err))

    ctx = BoundaryContext(pll=pll, ar=ar, sim=sim, band=(lo, hi),
                          n_cycles=n_cycles)
    return DomainComparison(
        bands=bands,
        skipped=skipped,
        band_used=(lo, hi),
        clip_reasons=clip_reasons,
        jitter_sim_fs=rms_jitter_fs(f_s, s_s, sim.f0, lo, hi),
        jitter_model_fs=rms_jitter_fs(ar.f, model_total, ar.f0, lo, hi),
        flags=active_flags(ctx),
        notes=list(ar.notes) + list(sim.notes),
        psd_source=source,
        model_reading=reading,
    )


@dataclass(frozen=True)
class KnownGap:
    """A confirmed cross-domain model gap, pinned so it cannot rot.

    Entries are added when the sweep finds an out-of-tolerance point whose
    cause is a real model limitation too large to fix inline.  ``pinned_db``
    is the measured worst-band deviation at ``point_id``; the sweep
    re-measures it on every run and fails if it drifts by more than
    ``slack_db`` in either direction -- so this register is measured, not
    remembered, without the roadmap generator having to run simulations.
    """

    point_id: str
    code: str
    pinned_db: float
    statement: str
    slack_db: float = 0.75


#: Confirmed by the calibration sweep (120k cycles, seed 1), rendered into
#: docs/roadmap.md by docs/gen_roadmap.py, and re-measured by
#: tests/test_cross_domain_sweep.py on every CI run -- an entry that drifts
#: more than its slack in either direction fails the sweep, so these numbers
#: are measured, not remembered.
CROSS_DOMAIN_GAPS: tuple[KnownGap, ...] = (
    # Six entries stood here until 2026-12-22, attributed to the continuous-
    # time model: cppll-fref-x0.5 3.87 ("ct-peaking"), cppll-ugb-x1.6 4.33
    # and -x1.9 5.58 ("ct-knee"), cppll-pm45 2.57 ("ct-filter-shape"),
    # cppll-fine-m8 2.78 ("engine-pulse-shape"), spll-fref-x0.5 2.08.  None
    # of them was the model.  The engines read the control voltage once per
    # period and held it; an oscillator integrates it.  With the phase
    # advanced by the period mean they read 1.01 / 1.11 / 1.42 / 0.60 / 0.21
    # / 0.38 dB, inside tolerance, and tests/test_cross_domain_sweep.py
    # ::test_points_the_held_control_voltage_had_opened keeps them there.
    # What is left is the rise toward fref/4 the ct-approx boundary states,
    # 1.7 dB at its worst.
    # Five dsm-tonal entries stood here until 2026-12 (cppll_frac-fref-x0.5
    # 3.90; sspll_frac stock 6.84, fref-x0.5 4.40, fref-x2.0 9.32, near-int
    # 6.79).  All five were of one mismatch, and it was not tonality: the
    # model budgeted the 1 % frac.dtc.gain_error_residual while the run had
    # its gain LMS on and an exact DTC.  With one rule for both domains
    # (arch.base.dtc_gain_error) they read 2.63 / 1.29 / 1.61 / 1.08 / 1.08,
    # inside tolerance.  What the statement describes is real, but only for
    # an error nothing corrects -- the entry below.
    KnownGap("sspll_frac-lms-off", "dsm-tonal", 6.32,
             "Fractional SSPLL with no gain LMS, so the 1 % DTC gain error "
             "is in both domains: frac=0.2503 is near-rational, the residue "
             "the error leaves is nearly periodic, and its power sits in "
             "lines at fref/4 harmonics (-52.0 / -54.6 dBc, which the spur "
             "table predicts to 0.03 dB) rather than in the white floor the "
             "noise budget also carries for it.  In band the PSD reads ~6 dB "
             "below the model: 326 fs budgeted, 169 fs measured, same band."),
    KnownGap("mdll-fref-x2.0", "zoh-approx", 3.45,
             "MDLL at twice the design fref: the 1-ZOH oscillator NTF "
             "approximation sits at the edge of its 3.5 dB tolerance."),
    KnownGap("adpll-intn-tdc-x4", "tdc-dead-zone", 13.91,
             "TDC ADPLL at integer N with a 4x coarser TDC (2 ps, 0.05 bin "
             "of dither): the loop parks inside one bin and limit-cycles; "
             "simulate() reads +14 dB at the lowest comparison band, and "
             "+11 to +20 dB per decade from 1 kHz to 100 kHz on a 1.6M-cycle "
             "record.  Issue #76; the same loop with the stock 0.5 ps TDC is "
             "the adpll-intn point, within 0.6 dB."),
    KnownGap("adpll-tdc-ge", "tdc-gain-error", 19.94,
             "TDC ADPLL, stock fractional channel, TDC gain error +0.05 left "
             "uncalibrated: the 507 kHz-1.11 MHz band holds the sawtooth's "
             "600 kHz line (-32.3 dBc in both domains), which analyze() "
             "reports in the spur table and this comparison does not add to "
             "the noise total.  Between the lines the two agree within "
             "0.7 dB (tests/test_adpll_tdc_gain_error.py)."),
    KnownGap("adpll-intn-tdc-ge", "tdc-gain-error", 6.20,
             "TDC ADPLL at integer N with TDC gain error +0.05: the loop "
             "locks on the period wrap, where the gain error is a step of "
             "0.05 period in the detector; simulate() reads +6 dB from 2.4 "
             "to 11.5 MHz and 2.6-3.7 dB less below 500 kHz.  Not modelled: "
             "analyze() says so in a note.  -0.05 on the same loop reads "
             "0.9 dB."),
    KnownGap("adpll-kdco-x16", "dco-dither-white", 3.23,
             "TDC ADPLL with a 16x coarser DCO step (320 kHz/LSB): the "
             "tuning word moves 0.04 LSB RMS, its first-order dither "
             "repeats, and dco_quant -- 98 % of the budget above fref/10 "
             "-- is not the white term analyze() carries.  simulate() "
             "reads 2.8 dB under the model at 5-11 MHz and 3.2 dB over it "
             "at 11-25 MHz (three seeds within 0.1 dB).  The same loop at "
             "4x the step, 0.15 LSB, is the adpll-kdco-x4 point: flagged, "
             "within 0.9 dB."),
    KnownGap("cppll_frac-doubler", "doubler-fracn", 8.45,
             "Fractional CPPLL with a 0.5 % reference-doubler duty error: "
             "the fref/2 ripple, sampled at the DSM-dithered edge instants, "
             "folds quantisation residue in band; simulate() reads +8.5 dB "
             "at 147-267 kHz and +4.6 dB in the next band, converging on the "
             "model above 900 kHz.  Not modelled: analyze() says so in a "
             "note.  The integer-N loop with 2 % (cppll-doubler) is within "
             "2 dB, the same as without the doubler."),
    # Three adpll_bb off-plan entries (12-16 dB) were pinned here briefly
    # and removed the same day: the numbers measured a sweep-harness bug
    # (fref scaled without keeping cfg.frac.frac consistent, so the loop
    # locked to the configured fraction megahertz away from cfg.fout), not
    # the tool.  With consistent configs those points sit at 3.7-4.7 dB,
    # inside their flagged allowance.
)
