"""Issue #94: the ADPLL's linear model has two spectra and reports both.

A loop that samples the DCO once per reference period and holds its
frequency correction until the next has a phase *at the reference instants*
and a phase *of the output*, and beyond a fraction of fref they are different
curves.  analyze() used to return a third thing -- the instants' transfer
functions applied to continuous-time sources at every offset -- whose
in-band plateau came back at fref and went into jitter_fs (118.09 fs on the
stock loop, of which 105.6 is below fref/2).

What is checked here, and against what:

* the continuous-time oscillator term, against a loop stepped 32 times per
  reference period that shares no code with the library's engine -- the
  engine has the DCO's noise only at the instants, so it cannot check this;
* ``pn_sampled``, against simulate()'s reference-rate record up to 0.45 fref
  with every noise source on;
* ``pn_breakdown``, against that record joined by straight lines (which is
  what ``phi_v += fv * tref`` makes of everything but the DCO's own noise)
  out to 1.9 fref.
"""
from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest
from scipy.signal import welch

from pllsim import presets
from pllsim.arch.adpll import ADPLL, RECORD_NOTE
from pllsim.core.freqresp import FreqResponse
from pllsim.core.jitter import rms_jitter_fs
from pllsim.core.noise import (
    DcoQuantPhase,
    FlickerFloorPhase,
    Folded,
    HeldOscillatorImages,
    LeesonOscillator,
    NoisePath,
    SampledOscillator,
    fold_offset,
    output_psd,
)
from pllsim.validation import _model_total, compare_domains

ADPLLS = ("adpll_100m_10p05g", "adpll_bb_100m_10p05g",
          "bench_dartizio23_adpllbb_500m_9p2515g")


def _l(s):
    return 10.0 * np.log10(np.maximum(np.asarray(s, dtype=float), 1e-300) / 2.0)


def _rel(a, b, rel: float) -> bool:
    """Close to a relative tolerance and nothing else.

    Not ``np.allclose(a, b, rtol=rel)``, which keeps numpy's absolute
    tolerance of 1e-8, and not ``pytest.approx(b, rel=rel)``, which keeps
    pytest's of 1e-12: these are PSDs of 1e-12 to 1e-20 rad^2/Hz, and any
    two of them are "close" by either.  The first cut of this file used
    both, and four broken versions of the model passed it -- three of the
    images term, and the wrap-noise level read from the wrong spectrum.
    """
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    return bool(np.all(np.isfinite(a)) and np.all(np.abs(a - b) <= rel * np.abs(b)))


def _windows(x, fs, nper, wins):
    """Welch estimate averaged over each (lo, hi) window, and the bins used."""
    f, p = welch(x - x.mean(), fs=fs, nperseg=nper, noverlap=nper // 2,
                 detrend="linear")
    out = []
    for lo, hi in wins:
        m = (f >= lo) & (f <= hi)
        assert m.sum() >= 8, (lo, hi, int(m.sum()))
        out.append((f[m], float(p[m].mean())))
    return out


# ------------------------------------------------- the oscillator's own noise

#: the stepped loop: reference rate, sub-steps per period, periods
FS, M, N = 100e6, 32, 1 << 18
SW = 1e-10                      # variance of one sub-step of the walk [rad^2]
#: proportional gains: unity gain at 4.9 MHz and at 13.9 MHz (fref/7).  The
#: integral gain is KP^2/8 in both.
NARROW, WIDE = 0.3, 0.8


def _stepped_loop(seed: int, kp: float) -> np.ndarray:
    """Output phase at FS*M of a type-II loop that reads the oscillator once
    per reference period and holds the frequency correction until the next.

    The oscillator's noise is a random walk at the sub-step rate, so it
    exists between the instants -- which the library's engine does not have.
    """
    ki = kp ** 2 / 8.0
    rng = np.random.default_rng(seed)
    d = np.cumsum(rng.normal(0.0, np.sqrt(SW), N * M))
    dk = d[::M]
    c = np.zeros(N + 1)
    integ = 0.0
    for k in range(N):
        y = dk[k] + c[k]                 # the phase the detector samples
        integ += ki * y
        c[k + 1] = c[k] - (kp * y + integ)
    # held frequency: the correction is the straight line between instants
    ramp = np.arange(M)[None, :] / M
    cc = (c[:-1, None] + (c[1:, None] - c[:-1, None]) * ramp).ravel()
    return (d + cc)[N * M // 8:]


def _stepped_model(f: np.ndarray, kp: float, *, images: bool = True,
                   hold: bool = True) -> np.ndarray:
    """The library's pieces on the stepped loop's own H(z)."""
    z1 = np.exp(-2j * np.pi * f / FS)
    g = (kp + kp ** 2 / 8.0 / (1.0 - z1)) * z1 / (1.0 - z1)
    h = FreqResponse(f, g / (1.0 + g))
    # a walk of variance SW per sub-step: S = 2 SW (FS M) / (2 pi f)^2
    osc = LeesonOscillator(name="dco", k2=SW * FS * M / (2.0 * np.pi ** 2))
    hd = FreqResponse.frequency_hold(f, FS) if hold else FreqResponse(f, np.ones_like(z1))
    paths = [NoisePath(osc, 1.0 - hd * h)]
    if images:
        paths.append(NoisePath(HeldOscillatorImages(name="dco", osc=osc, fs=FS), h))
    return output_psd(paths, f)["dco"]


#: (lo, hi) in units of the reference rate
STEPPED_WINDOWS = ((0.009, 0.011), (0.028, 0.032), (0.096, 0.104),
                   (0.29, 0.31), (0.44, 0.46), (0.68, 0.72), (0.88, 0.92),
                   (0.96, 0.98), (0.985, 0.995), (0.996, 0.999),
                   (1.001, 1.004), (1.01, 1.03), (1.08, 1.12), (1.48, 1.52),
                   (1.96, 1.98), (1.996, 1.999))
IN_BAND = STEPPED_WINDOWS.index((0.009, 0.011))
AT_RATE = STEPPED_WINDOWS.index((0.996, 0.999))
AT_TWICE = STEPPED_WINDOWS.index((1.996, 1.999))


@pytest.fixture(scope="module")
def stepped():
    out = {}
    for kp in (NARROW, WIDE):
        acc = np.zeros(len(STEPPED_WINDOWS))
        for seed in (7, 8):
            w = _windows(_stepped_loop(seed, kp), FS * M, 4096 * M,
                         [(a * FS, b * FS) for a, b in STEPPED_WINDOWS])
            acc += np.array([p for _f, p in w])
        out[kp] = ([f for f, _p in w], acc / 2.0)
    return out


def _stepped_dev(stepped, kp, **kw):
    grids, meas = stepped[kp]
    # the sub-stepped walk is itself a sequence, at FS*M: it reads
    # 1/sinc^2(f/(FS M)) over the continuous walk the library describes
    # (0.06 dB at 2 FS with M = 32), and the comparison takes that out
    return np.array([
        _l(p) - _l(np.mean(_stepped_model(f, kp, **kw) / np.sinc(f / (FS * M)) ** 2))
        for f, p in zip(grids, meas, strict=True)])


@pytest.mark.parametrize("kp", [NARROW, WIDE])
def test_oscillator_term_against_a_loop_stepped_inside_the_period(stepped, kp):
    """Sixteen windows from fref/100 to 2 fref, two loop bandwidths: 0.14 dB."""
    dev = _stepped_dev(stepped, kp)
    assert np.max(np.abs(dev)) < 0.3, dev.round(2)
    # and at the reference rate it is the free-running oscillator
    grids, meas = stepped[kp]
    for i in (AT_RATE, AT_RATE + 1, AT_TWICE):
        f = grids[i]
        free = np.mean(SW * FS * M / (2.0 * np.pi ** 2) / f ** 2
                       / np.sinc(f / (FS * M)) ** 2)
        assert abs(_l(meas[i]) - _l(free)) < 0.3


def test_what_each_piece_of_the_oscillator_term_is_for(stepped):
    """Take one piece out and say how far the result is from the stepped loop.

    Without the hold the term is the instants' 1 - H(z), which is the model
    this replaces: a null at the reference rate, where the output has the
    free-running oscillator, and up to 3 dB of error below it.

    Without the images the null is gone, but the loop is credited with
    removing noise it only moved.  Inside the bandwidth of a wide loop that
    is the largest term left: the walk at k*fref, folded to DC by the
    sampler and passed by |H| = 1, a white floor of k2 pi^2 / (3 fref^2).
    """
    no_hold = _stepped_dev(stepped, WIDE, hold=False, images=False)
    assert no_hold[AT_RATE] > 40.0 and no_hold[AT_TWICE] > 40.0, no_hold.round(1)
    assert no_hold[STEPPED_WINDOWS.index((0.68, 0.72))] < -2.5, no_hold.round(1)
    assert _stepped_dev(stepped, NARROW, hold=False, images=False)[AT_RATE] > 25.0

    full = _stepped_dev(stepped, WIDE)
    no_img = _stepped_dev(stepped, WIDE, images=False)
    assert 0.6 < no_img[IN_BAND] < 1.1, no_img.round(2)          # measured 0.84
    assert abs(full[IN_BAND]) < 0.2
    assert abs(no_img[AT_RATE] - full[AT_RATE]) < 0.01           # none of it at fref
    # the narrow loop barely has any: |H| is small where the walk folds from
    assert np.max(np.abs(_stepped_dev(stepped, NARROW, images=False)
                         - _stepped_dev(stepped, NARROW))) < 0.1
    # the floor itself, where the wide loop passes it
    z = SW * FS * M / (2.0 * np.pi ** 2) * np.pi ** 2 / (3.0 * FS ** 2)
    f = np.array([1e4, 1e5])
    got = HeldOscillatorImages(
        name="dco", fs=FS,
        osc=LeesonOscillator(name="dco", k2=SW * FS * M / (2.0 * np.pi ** 2))).psd(f)
    assert _rel(got, z, 2e-2)


# ------------------------------------------------------ against simulate()

N_SIM = 300_000


def _record(pll, seeds):
    c = pll.cfg
    return [pll.simulate(N_SIM, noise=True, seed=s).phase_err_out[N_SIM // 4:]
            for s in seeds], c.fref


def _model_mean(ar, which, key, f):
    d = getattr(ar, which)[key]
    return float(np.mean(np.interp(f, ar.f, d)))


def _fine_grid(fref, top):
    return np.unique(np.concatenate([
        np.geomspace(1e3, 0.02 * fref, 300),
        np.arange(0.02 * fref, top * fref, fref / 4000.0)]))


RECORD_WINDOWS = ((0.009, 0.011), (0.028, 0.032), (0.096, 0.104),
                  (0.194, 0.206), (0.29, 0.31), (0.39, 0.41), (0.44, 0.46))


@pytest.mark.parametrize(("name", "tol", "bias"), [
    # stock TDC loop: within 0.3 dB of the record from fref/100 to 0.45 fref
    ("adpll_100m_10p05g", 0.45, 0.0),
    # the bang-bang loops carry the linearization's own error, which this
    # change neither made nor mended: the stock one reads 1.2-1.3 dB under
    # its model from fref/10 up (and 2-3 dB over it inside the loop
    # bandwidth, not asserted here)
    ("adpll_bb_100m_10p05g", 0.9, -0.7),
    ("bench_dartizio23_adpllbb_500m_9p2515g", 0.9, 0.3),
])
def test_sampled_reading_is_what_the_reference_rate_record_holds(name, tol, bias):
    pll = presets.ALL_PRESETS[name]()
    recs, fref = _record(pll, (1, 2))
    ar = pll.analyze(_fine_grid(fref, 0.5))
    wins = [(a * fref, b * fref) for a, b in RECORD_WINDOWS[2:]]
    acc = np.zeros(len(wins))
    for e in recs:
        w = _windows(e, fref, 4096, wins)
        acc += np.array([p for _f, p in w])
    dev = np.array([_l(a / len(recs)) - _l(_model_mean(ar, "pn_sampled", "total", f))
                    for a, (f, _p) in zip(acc, w, strict=True)])
    assert np.max(np.abs(dev - bias)) < tol, dev.round(2)


def test_the_two_readings_part_toward_half_the_reference_rate():
    """Why there are two: the record at 0.45 fref is 3 dB over the output.

    Nearly all of it is the DCO's random walk folding into the record
    (3.1 dB at 0.45 fref for white FM), which is in the instants and not in
    the output.  Comparing the record with the output's spectrum there, as
    every comparison did, reads a 3 dB model error that is not one.
    """
    pll = presets.adpll_100m_10p05g()
    recs, fref = _record(pll, (1, 2))
    ar = pll.analyze(_fine_grid(fref, 0.5))
    win = [(0.44 * fref, 0.46 * fref)]
    f, _ = _windows(recs[0], fref, 4096, win)[0]
    meas = _l(np.mean([_windows(e, fref, 4096, win)[0][1] for e in recs]))
    assert abs(meas - _l(_model_mean(ar, "pn_sampled", "total", f))) < 0.4
    assert 2.5 < meas - _l(_model_mean(ar, "pn_breakdown", "total", f)) < 3.5
    # inside the loop's reach the two are one curve
    lo = ar.f < fref / 100.0
    assert np.max(np.abs(_l(ar.pn_sampled["total"][lo])
                         - _l(ar.pn_breakdown["total"][lo]))) < 0.02


OUTPUT_WINDOWS = ((0.096, 0.104), (0.29, 0.31), (0.44, 0.46), (0.68, 0.72),
                  (0.88, 0.92), (1.08, 1.12), (1.46, 1.54), (1.86, 1.94))


def test_output_reading_is_the_record_joined_by_straight_lines():
    """Everything but the DCO's own noise, out to 1.9 fref.

    With the DCO silenced the engine's record, joined by straight lines, IS
    the continuous-time output: the frequency is held between instants.
    The DCO's own noise is left to the stepped loop above, because between
    instants the engine does not have it.
    """
    stock = presets.adpll_100m_10p05g()
    c = stock.cfg
    quiet = ADPLL(replace(c, osc=replace(c.osc, pn_dbchz=-250.0,
                                         pn_floor_dbchz=-300.0)))
    recs, fref = _record(quiet, (1, 2))
    m = 8
    wins = [(a * fref, b * fref) for a, b in OUTPUT_WINDOWS]
    acc = np.zeros(len(wins))
    for e in recs:
        fine = np.interp(np.arange(e.size * m) / m, np.arange(e.size), e)
        w = _windows(fine, fref * m, 4096 * m, wins)
        acc += np.array([p for _f, p in w])
    ar = quiet.analyze(_fine_grid(fref, 2.0))

    def joined(f):
        # straight lines drawn at m points per period are a sequence too:
        # the triangle's spectrum folds at m*fref, exactly
        # (x / sin x)^4 with x = pi f / (m fref) -- 1.0 dB at 1.5 fref and
        # 1.6 dB at 1.9 fref for m = 8
        x = np.pi * f / (m * fref)
        return np.interp(f, ar.f, ar.pn_breakdown["total"]) * (x / np.sin(x)) ** 4

    dev = np.array([_l(a / len(recs)) - _l(np.mean(joined(f)))
                    for a, (f, _p) in zip(acc, w, strict=True)])
    assert np.max(np.abs(dev)) < 0.3, dev.round(2)
    # the sequence's own transfers, read at these offsets, are what this
    # replaces: 20-45 dB over the output beyond fref/2
    old = np.array([_l(_model_mean(ar, "pn_sampled", "total", f))
                    - _l(a / len(recs)) for a, (f, _p) in zip(acc, w, strict=True)])
    assert np.all(old[3:] > 10.0), old.round(1)


# ------------------------------------------------- what analyze() now reports

@pytest.mark.parametrize("name", ADPLLS)
def test_no_copy_of_the_plateau_at_the_reference_rate(name):
    pll = presets.ALL_PRESETS[name]()
    c = pll.cfg
    f = np.array([0.999, 1.0, 1.001, 1.999, 2.0]) * c.fref
    bd = pll.analyze(f).pn_breakdown
    assert np.all(np.isfinite(bd["total"])) and np.all(bd["total"] > 0.0)
    free = c.osc.leeson("dco").psd(f)
    # the free-running DCO, and nothing else to a tenth of a dB
    assert np.max(np.abs(_l(bd["total"]) - _l(free))) < 0.1
    for k, v in bd.items():
        assert np.all(np.isfinite(v)), k
        if k not in ("total", "dco"):
            assert np.all(_l(v) < _l(free) - 30.0), k


@pytest.mark.parametrize(("name", "fs_default", "was"), [
    ("adpll_100m_10p05g", 105.78, 118.09),
    ("adpll_bb_100m_10p05g", 107.72, 141.83),
    ("bench_dartizio23_adpllbb_500m_9p2515g", 58.57, 58.60),
])
def test_jitter_is_the_outputs_and_does_not_depend_on_the_grid(name, fs_default, was):
    pll = presets.ALL_PRESETS[name]()
    c = pll.cfg
    ar = pll.analyze()
    assert ar.jitter_fs == pytest.approx(fs_default, abs=0.02)
    fine = pll.analyze(_fine_grid(c.fref, max(1.05, 1.05 * c.int_band[1] / c.fref)))
    # 118.09 against 115.79 before: the default grid could not resolve the
    # copy of the plateau it was integrating
    assert fine.jitter_fs == pytest.approx(ar.jitter_fs, rel=1.5e-3)
    lo, hi = c.int_band
    to_half = rms_jitter_fs(ar.f, ar.pn_breakdown["total"], c.fout, lo,
                            min(hi, c.fref / 2.0))
    assert to_half <= ar.jitter_fs
    assert ar.jitter_fs <= was + 0.01


@pytest.mark.parametrize("name", ADPLLS)
def test_every_term_but_the_dco_is_its_sequence_times_the_hold(name):
    pll = presets.ALL_PRESETS[name]()
    fref = pll.cfg.fref
    f = _fine_grid(fref, 2.2)
    f = f[np.abs(f / fref - np.round(f / fref)) > 1e-3]
    ar = pll.analyze(f)
    assert ar.sampled_fs == fref
    assert set(ar.pn_sampled) == set(ar.pn_breakdown)
    hold2 = np.sinc(f / fref) ** 4
    assert _rel(ar.ntfs["hold"].mag2(), hold2, 1e-12)
    for k in ar.pn_breakdown:
        if k in ("total", "dco"):
            continue
        assert _rel(ar.pn_breakdown[k], ar.pn_sampled[k] * hold2, 1e-9), k
    # the DCO is not: well beyond the loop it is its own Leeson line
    far = f > 0.6 * fref
    leeson = pll.cfg.osc.leeson("dco").psd(f)
    assert np.max(np.abs(_l(ar.pn_breakdown["dco"][far]) - _l(leeson[far]))) < 0.5
    assert np.max(_l(ar.pn_sampled["dco"][far] * hold2[far]) - _l(leeson[far])) < 0.0
    # and the sequence is periodic in fref
    g = np.array([0.013, 0.21, 0.37]) * fref
    a0, a1 = pll.analyze(g).pn_sampled, pll.analyze(g + fref).pn_sampled
    for k in a0:
        assert _rel(a0[k], a1[k], 1e-6), k


@pytest.mark.parametrize("name", ADPLLS[1:])
def test_bang_bang_loop_does_not_depend_on_where_it_is_read(name):
    """Kbb was solved on the caller's grid: 3.54e12 on the default one and
    3.65e12 on two points beyond fref/2, on the stock loop."""
    pll = presets.ALL_PRESETS[name]()
    fref = pll.cfg.fref
    probe = np.array([0.01 * fref])

    def kbb(grid):
        _gol, k, _sig = pll._gol_bbpd(np.asarray(grid, dtype=float))
        return float(k)

    ref = kbb(pll.analyze().f)
    for grid in (probe, np.array([1.1, 1.5]) * fref, np.geomspace(1e2, 1e9, 37)):
        assert kbb(grid) == ref
    a = pll.analyze()
    b = pll.analyze(np.array([1e5, 0.01 * fref, 1.1 * fref]))
    assert _rel(np.interp(probe, a.f, a.pn_breakdown["total"])[0],
                b.pn_breakdown["total"][1], 2e-3)


@pytest.mark.parametrize("name", ADPLLS)
def test_the_dco_row_is_two_paths_and_the_images_are_one_of_them(name):
    """On the stock loops the images are small, which is why this is an
    identity and not a measurement: without it nothing here would notice
    them missing.  (What they are worth on a fast loop is measured on the
    stepped one, above.)"""
    pll = presets.ALL_PRESETS[name]()
    c = pll.cfg
    f = np.array([1e3, 1e4, 1e5, 0.01 * c.fref, 0.1 * c.fref, 0.3 * c.fref])
    ar = pll.analyze(f)
    osc = c.osc.leeson("dco")
    h, hold = ar.ntfs["h"], ar.ntfs["hold"]
    direct = osc.psd(f) * (1.0 - hold * h).mag2()
    images = HeldOscillatorImages(name="dco", osc=osc, fs=c.fref).psd(f) * h.mag2()
    assert _rel(ar.pn_breakdown["dco"], direct + images, 1e-12)
    assert np.all(images > 0.0)
    # deep in band the loop has taken the walk out and the folded white FM,
    # k2 pi^2/(3 fref^2), is what is left under it
    assert _rel(images[0], osc.k2 * np.pi ** 2 / (3.0 * c.fref ** 2), 0.02)
    if name == "adpll_100m_10p05g":
        assert images[0] / direct[0] == pytest.approx(0.0126, abs=0.002)


def test_what_the_detector_sees_is_the_sequence():
    """Three figures are of the phase the detector samples, so they come
    from the record's reading.  The output's gives 101.79 fs and 1.5618e-12
    for the first two; the Leeson line unfolded gives Kbb = 3.54001e12."""
    pll = presets.adpll_100m_10p05g()
    c = pll.cfg
    fg = np.geomspace(1e3, c.fref / 2.0, 400)
    bd = pll.analyze(fg).pn_sampled
    s = bd["total"] - bd["tdc_quant"] - bd["dco_quant"]
    var = float(np.sum(0.5 * (s[1:] + s[:-1]) * np.diff(fg)))
    assert _rel(pll.tdc_dither_rms_s(), np.sqrt(var) / (2.0 * np.pi * c.fout), 1e-9)
    assert pll.tdc_dither_rms_s() * 1e15 == pytest.approx(102.179, rel=3e-4)
    ge = ADPLL(replace(c, tdc=replace(c.tdc, gain_error=0.05)))
    assert _rel(ge._tdc_gain_wrap_level(), 1.56834e-12, 3e-4)
    bb = presets.adpll_bb_100m_10p05g()
    assert float(bb._gol_bbpd(np.array([1e6]))[1]) == pytest.approx(3.53747e12, rel=1e-4)


def test_ramp_residual_follows_the_same_two_readings():
    c = presets.adpll_100m_10p05g().cfg
    pll = ADPLL(replace(c, tdc=replace(c.tdc, dither_lsb=2.0)))
    f = np.array([0.01, 0.1, 0.3, 0.7]) * c.fref
    out = pll.tdc_dither_mod_residual(f, 1e6)
    rec = pll.tdc_dither_mod_residual(f, 1e6, record=True)
    assert np.all(rec > 0.0)
    assert _rel(out, rec * np.sinc(f / c.fref) ** 4, 1e-12)


# ------------------------------------------- comparing the two domains, and
# ------------------------------------------- showing them on one plot

def test_the_comparator_reads_a_reference_rate_record_as_what_it_is():
    """To 0.45 fref the stock loop is within 0.3 dB in every band.  Against
    the output's spectrum the top band read 1.17 dB, all of it the DCO's
    folded walk, which the record has and the output does not."""
    pll = presets.adpll_100m_10p05g()
    band = (pll.analyze().loop.f_ugb / 10.0, 0.45 * pll.cfg.fref)
    d = compare_domains(pll, n_cycles=200_000, seed=3, band=band)
    assert (d.psd_source, d.model_reading) == ("ref", "sampled")
    assert d.worst_db < 0.4, [round(b.err_db, 2) for b in d.bands]
    assert abs(d.bands[-1].err_db) < 0.25
    assert d.jitter_sim_fs == pytest.approx(d.jitter_model_fs, rel=0.01)
    # the same record against the output's spectrum, as it was compared
    ar = pll.analyze()
    assert d.jitter_model_fs == pytest.approx(
        rms_jitter_fs(ar.f, ar.pn_sampled["total"], pll.cfg.fout, *d.band_used),
        rel=1e-12)
    assert d.jitter_model_fs != pytest.approx(
        rms_jitter_fs(ar.f, ar.pn_breakdown["total"], pll.cfg.fout, *d.band_used),
        rel=1e-3)
    assert _model_total(ar, "ref", pll.cfg.fref)[0] == "sampled"
    top = d.bands[-1]
    m = (ar.f >= top.f_lo) & (ar.f < top.f_hi)
    gap = _l(np.mean(ar.pn_sampled["total"][m])) - _l(np.mean(ar.pn_breakdown["total"][m]))
    assert 0.9 < gap < 1.5
    # a record at any other rate, or a model with one spectrum, is the output's
    assert _model_total(ar, "fine", 8 * pll.cfg.fref)[0] == "output"
    assert _model_total(ar, "fine", pll.cfg.fref)[0] == "output"
    assert _model_total(ar, "ref", 2 * pll.cfg.fref)[0] == "output"
    cp = presets.cppll_19p2m_4p8g().analyze()
    assert cp.pn_sampled is None and cp.sampled_fs is None
    assert _model_total(cp, "ref", 19.2e6)[0] == "output"


def test_the_overlay_draws_the_model_of_the_record_it_overlays():
    import matplotlib.pyplot as plt

    from pllsim.plotting import plot_pn_breakdown

    def dashed(fig):
        return [ln for ln in fig.axes[0].get_lines()
                if "reference instants" in str(ln.get_label())]

    pll = presets.adpll_100m_10p05g()
    ar, sim = pll.analyze(), pll.simulate(60_000, seed=1)
    fig = plot_pn_breakdown(ar, sim)
    (ln,) = dashed(fig)
    x, y = ln.get_xdata(), ln.get_ydata()
    # only as far as the record goes: past fref/2 this curve repeats
    assert x.max() <= 0.5 * pll.cfg.fref < 1.3 * x.max()
    assert np.allclose(y, _l(np.interp(x, ar.f, ar.pn_sampled["total"])), atol=1e-9)
    total = next(ln for ln in fig.axes[0].get_lines()
                 if ln.get_label() == "total (linear model)")
    at = int(np.argmin(np.abs(x - 0.45 * pll.cfg.fref)))
    out_there = np.interp(x[at], total.get_xdata(), total.get_ydata())
    assert 2.5 < y[at] - out_there < 3.5        # the gap the curve is there to explain
    plt.close(fig)
    # nothing to explain without a record, or on a loop with one spectrum
    fig = plot_pn_breakdown(ar, None)
    assert not dashed(fig)
    plt.close(fig)
    cp = presets.cppll_19p2m_4p8g()
    fig = plot_pn_breakdown(cp.analyze(), cp.simulate(30_000, seed=1))
    assert not dashed(fig)
    plt.close(fig)


@pytest.mark.parametrize("name", ADPLLS[:2])
def test_simulate_says_what_its_record_is(name):
    pll = presets.ALL_PRESETS[name]()
    noisy = pll.simulate(20_000, seed=1)
    assert noisy.notes.count(RECORD_NOTE) == 1
    assert "pn_sampled" in RECORD_NOTE and "reference instants" in RECORD_NOTE
    assert RECORD_NOTE not in pll.simulate(20_000, seed=1, noise=False).notes


# ----------------------------------------------------------------- the sources

def test_fold_offset():
    fs = 100e6
    f = np.array([1e3, 0.3, 0.5, 0.7, 1.0, 1.2, 2.5 - 1e-9]) * np.array(
        [1.0, fs, fs, fs, fs, fs, fs])
    got = fold_offset(f, fs)
    assert _rel(got[:4], [1e3, 0.3 * fs, 0.5 * fs, 0.3 * fs], 1e-9)
    assert 0.0 < got[4] <= 1e-10 * fs          # clamped, not zero
    assert got[5] == pytest.approx(0.2 * fs)
    assert got[6] == pytest.approx(0.5 * fs, rel=1e-6)


def test_folded_source_is_periodic_and_itself_inside_half_the_rate():
    fs = 52e6
    inner = FlickerFloorPhase.from_spot("ref", -150.0, 1e4, 30.0)
    src = Folded(name="ref", inner=inner, fs=fs)
    f = np.geomspace(1e2, 0.5 * fs, 50)
    assert np.array_equal(src.psd(f), inner.psd(f))
    assert _rel(src.psd(fs - f[:-1]), inner.psd(f[:-1]), 1e-6)
    assert _rel(src.psd(3 * fs + f[:-1]), inner.psd(f[:-1]), 1e-6)
    # the analogue source read at 0.7 fs is its floor; the sequence is not
    assert src.psd(np.array([fs - 1e3]))[0] > 100.0 * inner.psd(np.array([fs - 1e3]))[0]


def test_sampled_oscillator_is_the_sum_of_the_images_for_white_fm():
    fs = 100e6
    osc = LeesonOscillator(name="dco", k2=3.0, f_1f3=0.0, floor=0.0)
    f = np.array([0.01, 0.1, 0.25, 0.45, 0.5]) * fs
    k = np.arange(-200000, 200001)[:, None]
    images = np.sum(3.0 / (f[None, :] - k * fs) ** 2, axis=0)
    got = SampledOscillator(name="dco", osc=osc, fs=fs).psd(f)
    assert _rel(got, images, 2e-5)
    over = _l(got) - _l(osc.psd(f))
    assert np.allclose(over, [0.0014, 0.143, 0.912, 3.116, 3.922], atol=2e-3)
    # the floor is one band's worth, as the engine draws it
    with_floor = LeesonOscillator(name="dco", k2=3.0, floor=1e-15)
    assert _rel(SampledOscillator(name="dco", osc=with_floor, fs=fs).psd(f),
                got + 1e-15, 1e-12)


def test_held_images_are_the_walk_from_every_other_multiple_of_the_rate():
    fs = 100e6
    osc = LeesonOscillator(name="dco", k2=3.0, f_1f3=2e5, floor=1e-16)
    f = np.array([1e-5, 0.01, 0.1, 0.25, 0.45, 0.7, 1.3]) * fs
    k = np.concatenate([np.arange(-100000, 0), np.arange(1, 100001)])[:, None]
    d = np.abs(f[None, :] - k * fs)
    images = np.sum(3.0 / d ** 2 * (1.0 + 2e5 / d), axis=0)     # not the floor
    got = HeldOscillatorImages(name="dco", osc=osc, fs=fs).psd(f)
    assert _rel(got, np.sinc(f / fs) ** 4 * images, 3e-5)
    # the 1/f^3 part by itself, which is two parts in a thousand of that
    # sum and would hide inside its tolerance
    flick = got - HeldOscillatorImages(
        name="dco", fs=fs, osc=LeesonOscillator(name="dco", k2=3.0)).psd(f)
    want = np.sinc(f / fs) ** 4 * np.sum(3.0 * 2e5 / d ** 3, axis=0)
    assert _rel(flick[1:], want[1:], 2e-4)
    # the white-FM part alone is the sampled walk less the walk itself
    white = LeesonOscillator(name="dco", k2=3.0)
    want = np.sinc(f / fs) ** 4 * (
        SampledOscillator(name="dco", osc=white, fs=fs).psd(f) - 3.0 / f ** 2)
    assert _rel(HeldOscillatorImages(name="dco", osc=white, fs=fs).psd(f)[1:],
                want[1:], 1e-9)
    # the flicker part is NOT: the engine's sampled flicker is the line over
    # sinc^2, which is not a sum of images, and treating it as one puts a
    # 1/f term inside the loop bandwidth (-120 dBc/Hz at 1 kHz on the stock
    # loop, 7.8 dB over the DCO's whole share there) that no waveform has
    wrong = np.sinc(f / fs) ** 4 * (
        SampledOscillator(name="dco", osc=osc, fs=fs).psd(f) - 1e-16
        - 3.0 / f ** 2 * (1.0 + 2e5 / f))
    assert wrong[0] > 100.0 * got[0]
    # finite and vanishing at the multiples of the rate, where the two
    # factors of the line above are 0 and infinity
    at = HeldOscillatorImages(name="dco", osc=osc, fs=fs).psd(
        np.array([fs, 2 * fs, fs * (1 + 1e-9)]))
    assert np.all(np.isfinite(at)) and np.all(at >= 0.0)
    assert np.all(at < 1e-6 * got.min())
    low = HeldOscillatorImages(name="dco", osc=osc, fs=fs).psd(np.array([1e2, 1e4]))
    assert np.all(low >= 0.0) and np.all(low < 1e-6 * 3.0 / np.array([1e2, 1e4]) ** 2)


@pytest.mark.parametrize("order", [0, 1, 2])
def test_dco_quantization_is_a_sequence(order):
    fs, kdco = 100e6, 2.5e3
    src = DcoQuantPhase(name="dco_quant", kdco=kdco, fs=fs, order=order)
    f = np.array([1e3, 1e5, 0.01 * fs, 0.25 * fs, 0.45 * fs])
    s_df = kdco ** 2 / (6.0 * fs) * np.abs(2.0 * np.sin(np.pi * f / fs)) ** (2 * order)
    # the running sum of the held frequency error
    assert _rel(src.psd(f), s_df / (f * np.sinc(f / fs)) ** 2, 1e-9)
    assert _rel(src.psd(f + fs), src.psd(f), 1e-5)
    at = src.psd(np.array([fs, 2 * fs]))
    assert np.all(np.isfinite(at))
    if order == 1:
        assert _rel(src.psd(np.geomspace(1e2, 3 * fs, 40)),
                    kdco ** 2 * (2.0 * np.pi) ** 2 / (6.0 * fs ** 3), 1e-12)
    # as output phase it is this times the hold: finite and zero at the rate
    assert np.all(at * np.sinc(np.array([1.0, 2.0])) ** 4 < 1e-30)


def test_two_paths_with_one_name_are_one_line_of_the_budget():
    f = np.array([1e3, 1e4])
    one = FreqResponse(f, np.ones(2, dtype=complex))
    a = NoisePath(LeesonOscillator(name="x", k2=1.0), one)
    b = NoisePath(LeesonOscillator(name="x", k2=2.0), one * 2.0)
    c = NoisePath(LeesonOscillator(name="y", k2=5.0), one)
    bd = output_psd([a, b, c], f)
    assert sorted(bd) == ["total", "x", "y"]
    assert _rel(bd["x"], 9.0 / f ** 2, 1e-12)
    assert _rel(bd["total"], 14.0 / f ** 2, 1e-12)
