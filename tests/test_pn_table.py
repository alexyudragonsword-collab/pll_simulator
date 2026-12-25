"""OscConfig.pn_table: a measured or extracted phase-noise curve as the
oscillator, in both domains (issue #107, second half).

The first half of the issue made ``fit_leeson`` say when a curve is not a
Leeson shape.  This is what to do about it: use the curve.  The things held
here are the ones that were wrong, or could have been, on the way:

* a table sampled from a Leeson curve is that oscillator -- in analyze(),
  and in the record simulate() draws, *including* the images a phase read
  once per reference period carries.  The first generator folded nothing,
  and an MDLL on a table of its own triple read 10 % low in jitter;
* past its last point a table continues as the floor and walk its last
  points are fitted with, not as their straight line: a line through half a
  decade of a flattening curve reads its average slope (-9.0 dB/decade
  where the curve's own was -4.0), and continued a decade it sinks 9 dB
  under a floor nothing sinks under;
* with a table set the four Leeson fields do nothing, bit for bit, and both
  domains say so;
* the ADPLL has no place for one, and refuses it everywhere it could enter.
"""
from __future__ import annotations

import json
import warnings

import numpy as np
import pytest
from scipy.integrate import trapezoid
from scipy.signal import welch

import pllsim.core.colored as colored
from pllsim import corners, guiutil
from pllsim import export as export_mod
from pllsim.blocks.oscillator import OscConfig, Oscillator, pn_table_pairs
from pllsim.core.colored import OscPhaseNoiseGen, TablePhaseNoiseGen
from pllsim.core.noise import (
    TABLE_SLOPE_LIMITS,
    LeesonOscillator,
    SampledOscillator,
    TabulatedPhase,
    table_end_slopes,
)
from pllsim.guiutil import make_pll
from pllsim.validation import _has_flicker

ANALOG = ["cppll_19p2m_4p8g", "spll_100m_8g", "sspll_19p2m_4p8g",
          "ilcm_250m_12g", "mdll_150m_2p4g"]
OSC_TERM = {"cppll_19p2m_4p8g": "vco", "spll_100m_8g": "vco",
            "sspll_19p2m_4p8g": "vco", "ilcm_250m_12g": "osc",
            "mdll_150m_2p4g": "ring"}
TRIPLE = ("pn_dbchz", "pn_foffset", "pn_f1f3", "pn_floor_dbchz")
TYPED = "10k -80, 100k -105, 1M -127, 10M -147, 100M -155"


def ldbc(profile, f):
    return 10.0 * np.log10(profile.psd(np.asarray(f, dtype=float)) / 2.0)


def own_table(pll, lo=1e2, hi=1e9, per_decade=20):
    """The preset's own Leeson curve, sampled: (offsets, levels)."""
    f = np.logspace(np.log10(lo), np.log10(hi),
                    int(round(per_decade * np.log10(hi / lo))) + 1)
    return f, ldbc(pll.cfg.osc.leeson(), f)


def tabled(name, **kw):
    pll = make_pll(name)
    pll.cfg.osc.pn_table = own_table(pll, **kw)
    return pll


def humped(pll):
    """The issue's shape on this preset, taller: its Leeson curve with +10
    dB at 0.03 fref, where every loop here still shows its oscillator."""
    f, l = own_table(pll)
    return f, l + 10 * np.log10(
        1 + 9 * np.exp(-(np.log10(f / (0.03 * pll.cfg.fref)) / 0.3) ** 2))


# ------------------------------------------------------------- the field
def test_the_three_shapes_are_one_table():
    pairs = ((1e4, -95.2), (1e5, -118.0), (1e6, -138.5), (1e7, -150.0))
    f, l = np.array(pairs).T
    assert pn_table_pairs(pairs) == pairs
    assert pn_table_pairs((f, l)) == pairs                    # load_pn_csv's
    assert pn_table_pairs([list(p) for p in pairs]) == pairs  # a JSON file's
    assert pn_table_pairs(tuple(np.array(pairs).ravel())) == pairs   # a form's
    assert pn_table_pairs(pairs[::-1]) == pairs               # sorted
    assert pn_table_pairs(None) is None
    assert all(type(x) is float for p in pn_table_pairs((f, l)) for x in p)
    # two columns of two are two pairs: there is no telling them apart, and
    # a two-point table typed as pairs is the commoner thing to mean
    assert pn_table_pairs(((1e4, -90.0), (1e5, -110.0))) == ((1e4, -90.0), (1e5, -110.0))


@pytest.mark.parametrize("raw, says", [
    ((1e4, -90.0, 1e5), "3 numbers do not make"),
    ((1e4, -90.0), "2 numbers do not make"),
    (((1e4, -90.0),), "two points at least"),
    (((1e4, -90.0), (1e4, -95.0)), "one offset twice"),
    (((0.0, -90.0), (1e4, -95.0)), "offsets must be positive"),
    (((-1e3, -90.0), (1e4, -95.0)), "offsets must be positive"),
    (((1e3, float("nan")), (1e4, -95.0)), "not a number"),
    (((1e3, -90.0), (1e4, float("inf"))), "not a number"),
    (((1e3, -90.0, 1.0), (1e4, -95.0, 2.0), (1e5, -99.0, 3.0)), "pairs"),
    ("abc", "pairs"),
])
def test_what_is_not_a_table_is_refused(raw, says):
    with pytest.raises(ValueError, match=says):
        pn_table_pairs(raw)
    with pytest.raises(ValueError, match=says):
        OscConfig(f0=4.8e9, gain=50e6, pn_table=raw)


def test_the_config_validates_the_table_and_writes_nothing():
    """Every config's __post_init__ here is a pure validator, because
    guiutil._revalidate re-runs it on each form edit
    (tests/test_config_validation.py walks the source for an assignment).
    So the field keeps the shape it was given and the two readers give the
    one sorted form -- for a table set at construction or after it."""
    f, l = np.logspace(4, 8, 50), np.linspace(-80, -150, 50)
    want = tuple(zip(f.tolist(), l.tolist(), strict=True))
    osc = OscConfig(f0=4.8e9, gain=50e6, pn_table=(f[::-1], l[::-1]))
    assert osc.pn_table[0][0] == 1e8                   # as given
    assert osc.table_points_pairs() == want            # as read
    osc.__post_init__()                                # what _revalidate does
    assert osc.pn_table[0][0] == 1e8
    ft, lt = osc.table_points()
    assert np.array_equal(ft, f) and np.array_equal(lt, l)
    osc.pn_table = tuple(np.array(want).ravel())       # what a form box sets
    assert osc.table_points_pairs() == want
    assert OscConfig(f0=1e9, gain=1e6).table_points() is None
    assert OscConfig(f0=1e9, gain=1e6).table_points_pairs() == ()


def test_a_table_has_no_leeson_coefficients_and_says_where_to_look():
    osc = OscConfig(f0=4.8e9, gain=50e6)
    assert isinstance(osc.phase_source("vco"), LeesonOscillator)
    assert osc.phase_source("x").psd(np.array([1e6]))[0] == \
        osc.leeson("x").psd(np.array([1e6]))[0]
    osc.pn_table = ((1e4, -90.0), (1e5, -112.0), (1e6, -133.0))
    with pytest.raises(ValueError, match=r"use OscConfig\.phase_source\(\)"):
        osc.leeson()
    src = osc.phase_source("ring")
    assert isinstance(src, TabulatedPhase) and src.name == "ring"
    assert src.f_lo == 1e4 and src.f_hi == 1e6
    # dBc/Hz in, double-sideband S_phi out: L = S/2
    assert src.psd(np.array([1e5]))[0] == pytest.approx(2 * 10 ** -11.2, rel=1e-12)


# ------------------------------------------------- outside the table's range
def test_held_ends_are_still_the_default_of_the_bare_profile():
    """TabulatedPhase without slopes is what it always was: this change
    gives OscConfig a way to continue a table, it does not move a caller
    who built the profile by hand."""
    t = TabulatedPhase(name="x", unit="rad^2/Hz", f_pts=(1e4, 1e5, 1e6),
                       l_dbc_pts=(-90.0, -112.0, -133.0))
    got = 10 * np.log10(t.psd(np.array([1e2, 1e4, 1e6, 1e9])) / 2)
    assert np.allclose(got, [-90.0, -90.0, -133.0, -133.0], atol=1e-12)
    assert t.floor == pytest.approx(2 * 10 ** -13.3)


@pytest.mark.parametrize("name", ["spll_100m_8g", "mdll_150m_2p4g",
                                  "cppll_19p2m_4p8g"])
def test_a_table_that_ends_on_the_knee_continues_as_its_floor_and_walk(name):
    """A table to 100 MHz stops a third of the way onto these floors.  Its
    last half decade, as a line, falls 8-18 dB/decade; the curve itself is
    flatter there.  Read as floor + walk it continues as the Leeson curve it
    was sampled from: within 0.25 dB out to 1 GHz, the floor found within
    0.3 dB.  (As a line it was 1.4-3.8 dB under at 1 GHz, and with the split
    read off the line's slope the record came out up to 1 dB high at
    fref/2.)"""
    pll = make_pll(name)
    lee = pll.cfg.osc.leeson()
    f, l = own_table(pll, hi=1e8)
    lo, hi, n_lo, n_hi = table_end_slopes(f, l)
    line = float(np.polyfit(np.log10(f[-n_hi:]), l[-n_hi:], 1)[0])
    local = float(np.diff(ldbc(lee, [1e8 / 1.001, 1e8 * 1.001]))[0]
                  / np.log10(1.001 ** 2))
    assert -20.0 < line < hi < 0.0, (line, hi)
    assert hi == pytest.approx(local, abs=0.6), (hi, local, line)
    assert n_hi == 11                      # half a decade at 20 per decade
    pll.cfg.osc.pn_table = (f, l)
    src = pll.cfg.osc.phase_source()
    assert 10 * np.log10(src.floor / lee.floor) == pytest.approx(0.0, abs=0.3)
    above = np.logspace(8, 9, 40)
    d = ldbc(src, above) - ldbc(lee, above)
    assert np.max(np.abs(d)) < 0.25, d
    assert d[0] == pytest.approx(0.0, abs=1e-9)          # continuous at f_hi
    # the straight line this replaces, for the size of the thing
    sunk = l[-1] + line * 1.0 - ldbc(lee, [1e9])[0]
    assert sunk < -1.3, sunk


def test_end_slopes_on_shapes_that_are_not_on_a_knee():
    f = np.logspace(4, 8, 41)
    dec = np.log10(f / 1e4)
    lo, hi, n_lo, n_hi = table_end_slopes(f, -60 - 30 * dec)
    assert (lo, hi) == pytest.approx((-30.0, -30.0), abs=1e-9) and n_lo == n_hi == 6
    assert table_end_slopes(f, -60 - 20 * dec)[1] == pytest.approx(-20.0, abs=1e-6)
    # flat is exactly flat (the notes and the image sum both test for it)
    assert table_end_slopes(f, np.full(f.size, -150.0))[1] == 0.0
    # phase noise does not rise with offset, and nothing falls past 1/f^4
    assert table_end_slopes(f, -150 + 3 * dec)[:2] == (0.0, 0.0)
    assert table_end_slopes(f, -60 - 50 * dec)[:2] == TABLE_SLOPE_LIMITS[:1] * 2
    # three points at least, however sparse the table
    assert table_end_slopes([1e4, 1e5, 1e6, 1e7], [-80, -105, -127, -147])[2:] == (3, 3)
    assert table_end_slopes([1e4, 1e6], [-80, -120]) == pytest.approx((-20, -20, 2, 2))


def test_the_knee_fit_survives_measurement_scatter():
    """0.5 dB of scatter on every point, 400 draws: the slope at the last
    point stays within 2 dB/decade of the clean one in 90 % of them.  Two
    points 1/20 of a decade apart would read +-14 dB/decade."""
    lee = make_pll("spll_100m_8g").cfg.osc.leeson()
    f = np.logspace(4, 8, 41)
    l = ldbc(lee, f)
    clean = table_end_slopes(f, l)[1]
    rng = np.random.default_rng(0)
    got = np.array([table_end_slopes(f, l + rng.normal(0, 0.5, f.size))[1]
                    for _ in range(400)])
    p5, p95 = np.percentile(got, [5, 95])
    assert clean - 2.0 < p5 < p95 < clean + 2.0, (clean, p5, p95)
    assert np.median(got) == pytest.approx(clean, abs=0.3)


def test_below_the_table_it_is_the_line_of_its_lowest_points():
    pll = tabled("spll_100m_8g", lo=1e4, hi=1e9)
    src = pll.cfg.osc.phase_source()
    lo = table_end_slopes(*pll.cfg.osc.table_points())[0]
    assert -30.0 < lo < -20.0            # between the walk and its flicker
    got = ldbc(src, [1e2, 1e3, 1e4])
    assert got[0] - got[2] == pytest.approx(-2 * lo, abs=1e-9)
    assert got[1] - got[2] == pytest.approx(-lo, abs=1e-9)


# ------------------------------------------------------------ analyze()
@pytest.mark.parametrize("name", ANALOG)
def test_a_table_of_the_triple_is_the_triple_in_analyze(name):
    """The issue's acceptance: "a table sampled from a Leeson curve gives
    the same analyze() result as the triple within the interpolation
    error".  At 20 points per decade that error is 0.0064 dB on the
    oscillator's term (0.029 at 10, 0.11 at 5) and under 0.02 % in jitter."""
    base = make_pll(name).analyze()
    got = tabled(name).analyze()
    key = OSC_TERM[name]
    d = 10 * np.log10(got.pn_breakdown[key] / base.pn_breakdown[key])
    assert np.max(np.abs(d)) < 0.01, np.max(np.abs(d))
    assert np.min(d) > -1e-9             # a chord of a convex curve: above
    assert got.jitter_fs == pytest.approx(base.jitter_fs, rel=2e-4)
    assert got.jitter_fs > base.jitter_fs
    for k in base.pn_breakdown:          # and nothing else moved at all
        if k not in (key, "total"):
            assert np.array_equal(got.pn_breakdown[k], base.pn_breakdown[k]), k
    coarse = tabled(name, per_decade=5).analyze()
    d5 = 10 * np.log10(coarse.pn_breakdown[key] / base.pn_breakdown[key])
    assert 0.08 < np.max(d5) < 0.13, np.max(d5)


def test_the_issues_example_runs_without_the_fit():
    """The 50-point curve of the issue (a hump at 3 MHz that the triple
    cannot hold) on spll_100m_8g.  With pn_table the oscillator's term *is*
    the curve through the loop: the table over the triple, point by point,
    is that ratio in the output -- the loop is the same loop."""
    f = np.logspace(4, 8, 50)
    hump = 1 + 2 * np.exp(-(np.log10(f / 3e6) / 0.3) ** 2)
    l = 10 * np.log10(3e-10 * (1e6 / f) ** 2 * (1 + 4e4 / f) * hump)
    grid = np.logspace(4, 8, 2000)
    base = make_pll("spll_100m_8g")
    pll = make_pll("spll_100m_8g")
    pll.cfg.osc.pn_table = (f, l)
    a, a0 = pll.analyze(grid), base.analyze(grid)
    want = 2 * 10 ** (np.interp(np.log10(grid), np.log10(f), l) / 10)
    ratio = a.pn_breakdown["vco"] / a0.pn_breakdown["vco"]
    assert np.allclose(ratio, want / base.cfg.osc.leeson().psd(grid), rtol=1e-9)
    # inside the table nothing was continued, so nothing is said about it
    assert [n for n in a.notes if "pn_table" in n] == [
        "oscillator noise is read from pn_table (50 points, 1e+04 to 1e+08 Hz); "
        "pn_dbchz, pn_foffset, pn_f1f3 and pn_floor_dbchz are not used"]
    # the number the issue was after: the hump's share of the jitter
    flat = make_pll("spll_100m_8g")
    flat.cfg.osc.pn_table = (f, l - 10 * np.log10(hump))
    j, j_flat = pll.analyze().jitter_fs, flat.analyze().jitter_fs
    assert (j, j_flat) == pytest.approx((815.3, 632.3), abs=0.1)


@pytest.mark.parametrize("name", ANALOG)
def test_with_a_table_the_triple_is_not_read_in_either_domain(name):
    """Bit for bit: the note that says so is a claim about the engines."""
    def both(pll):
        a, s = pll.analyze(), pll.simulate(4000, seed=3)
        return (a.pn_breakdown["total"].tobytes(), a.jitter_fs, tuple(a.notes),
                s.phase_err_out.tobytes(), s.jitter_fs, tuple(s.notes))

    base = both(tabled(name))
    for fld, value in zip(TRIPLE, (-80.0, 3e5, 5e6, -120.0), strict=True):
        pll = tabled(name)
        setattr(pll.cfg.osc, fld, value)
        assert both(pll) == base, fld
        plain = make_pll(name)                       # ... and it is read without
        setattr(plain.cfg.osc, fld, value)
        assert plain.analyze().jitter_fs != make_pll(name).analyze().jitter_fs, fld


def test_analyze_says_what_it_read_and_where_it_had_to_continue():
    grid = np.logspace(2, 9, 400)
    pll = tabled("spll_100m_8g", lo=1e4, hi=10 ** 7.5)
    told = [n for n in pll.analyze(grid).notes if "pn_table" in n]
    assert told == [
        "oscillator noise is read from pn_table (71 points, 1e+04 to 3.16e+07 "
        "Hz); pn_dbchz, pn_foffset, pn_f1f3 and pn_floor_dbchz are not used",
        "pn_table starts at 1e+04 Hz: below that, down to 100 Hz, it is "
        "continued at -29.4 dB/decade, the slope of its lowest 11 points; "
        "not measured",
        "pn_table ends at 3.16e+07 Hz: above that, up to 1e+09 Hz, it is "
        "continued as a floor of -152.2 dBc/Hz plus a 20 dB/decade fall, "
        "fitted to its highest 11 points; not measured"], told
    # a grid inside the table: only the first
    inside = [n for n in pll.analyze(np.logspace(4, 7.5, 200)).notes if "pn_table" in n]
    assert len(inside) == 1 and inside[0] == told[0]
    # the other two ways a table can end
    f = np.logspace(4, 7, 31)
    pll.cfg.osc.pn_table = (f, -80 - 26 * np.log10(f / 1e4))
    steep = [n for n in pll.analyze(grid).notes if "pn_table ends" in n]
    assert steep == ["pn_table ends at 1e+07 Hz: above that, up to 1e+09 Hz, it is "
                     "continued at -26.0 dB/decade, the slope of its highest 6 "
                     "points; not measured"], steep
    pll.cfg.osc.pn_table = (f, np.full(f.size, -150.0))
    flat = [n for n in pll.analyze(grid).notes if "pn_table ends" in n]
    assert flat == ["pn_table ends at 1e+07 Hz: above that, up to 1e+09 Hz, it is "
                    "continued flat at its last value: its highest 6 points do not "
                    "fall; not measured"], flat
    pll.cfg.osc.pn_table = (f, -80 - 55 * np.log10(f / 1e4))
    limit = [n for n in pll.analyze(grid).notes if "pn_table" in n][1:]
    assert all("-40.0 dB/decade" in n and "the limit a table is continued with" in n
               for n in limit) and len(limit) == 2, limit
    assert not [n for n in make_pll("spll_100m_8g").analyze(grid).notes
                if "pn_table" in n]


# ---------------------------------------------------- the time-domain record
@pytest.mark.parametrize("name", ["spll_100m_8g", "mdll_150m_2p4g",
                                  "cppll_19p2m_4p8g"])
@pytest.mark.parametrize("top", [1e8, 1e9, 1e10])
def test_the_record_of_a_leeson_table_is_the_record_of_the_triple(name, top):
    """What a phase read once per period holds is the curve plus the images
    of its walk, with the floor held to one band.  For the triple that is
    SampledOscillator, in closed form.  The table's generator has to arrive
    at the same spectrum from the points alone -- wherever the table stops:
    on the floor (10 GHz), on the knee (100 MHz), in between."""
    pll = make_pll(name)
    fs = pll.cfg.fref
    lee = pll.cfg.osc.leeson()
    pll.cfg.osc.pn_table = own_table(pll, hi=top)
    gen = TablePhaseNoiseGen(pll.cfg.osc.phase_source(), fs, np.random.default_rng(0))
    x = np.array([1e-3, 1e-2, 0.1, 0.25, 0.4, 0.5]) * fs
    want = SampledOscillator(name="x", osc=lee, fs=fs).psd(x)
    d = 10 * np.log10(gen.record_psd(x) / want)
    assert np.max(np.abs(d)) < 0.05, d
    # and the images are most of it at the band edge: without them the
    # record is the continuous curve, 1.7-3.9 dB under
    bare = 10 * np.log10(lee.psd(x[-1:]) / want[-1:])[0]
    assert bare < -1.5, bare


def test_a_table_that_never_reaches_a_floor_folds_all_of_itself():
    """Ending at 20 dB/decade or steeper there is no floor to hold back:
    every image is walk, and the sum over them has to converge by its tail
    (the last image summed is 64 fs out; beyond is an integral).  Pure
    white FM is the case with a closed form: the folded sum is
    k2 pi^2 / (fs sin(pi f/fs))^2."""
    fs, k2 = 1e8, 1e-2
    f = np.logspace(3, 9, 121)
    osc = OscConfig(f0=8e9, gain=1e6, pn_table=(f, 10 * np.log10(k2 / f ** 2 / 2)))
    src = osc.phase_source()
    assert src.slope_hi == -20.0 and src.floor == 0.0
    gen = TablePhaseNoiseGen(src, fs, np.random.default_rng(0))
    x = np.array([1e-3, 0.1, 0.25, 0.5]) * fs
    want = k2 * np.pi ** 2 / (fs * np.sin(np.pi * x / fs)) ** 2
    # atol=0: these are 1e-17 rad^2/Hz, and allclose's default absolute
    # tolerance of 1e-8 passed this line with the tail deleted
    assert np.allclose(gen.record_psd(x), want, rtol=5e-4, atol=0), \
        gen.record_psd(x) / want
    # so its increments are white, which is what a random walk's are
    inc = gen._increment_psd(np.linspace(1e5, fs / 2, 50))
    assert np.ptp(10 * np.log10(inc)) < 0.02


def test_the_generated_record_has_the_spectrum_it_was_asked_for():
    """Seeded, 2^20 cycles, the phase increments against their target from
    four bins up to 0.45 fs.  The whole record is one synthesis, so the
    table is in it down to fs/n: the band under fs/65536 -- where the
    triple's flicker, drawn 65536 at a time, is not faithful -- reads as
    true as the rest.  Drawn in pieces of 2^15 instead, that band is
    several dB down; which is why a record longer than TABLE_BLOCK says so."""
    pll = make_pll("spll_100m_8g")
    fs, n = pll.cfg.fref, 1 << 20
    pll.cfg.osc.pn_table = own_table(pll, lo=10.0)
    src = pll.cfg.osc.phase_source()
    edges = [4 * fs / n, fs / 65536, 1e4, 1e5, 1e6, 1e7, 0.45 * fs]

    def bands(block):
        old = colored.TABLE_BLOCK
        colored.TABLE_BLOCK = block
        try:
            gen = TablePhaseNoiseGen(src, fs, np.random.default_rng(5))
            d, add = gen.steps(n)
        finally:
            colored.TABLE_BLOCK = old
        assert not add.any()                       # one process, nothing beside it
        fw, sw = welch(d, fs=fs, nperseg=n // 4, window="hann", detrend=False)
        out = []
        for lo, hi in zip(edges[:-1], edges[1:], strict=True):
            m = (fw >= lo) & (fw < hi)
            out.append(10 * np.log10(np.sum(sw[m]) / np.sum(gen._increment_psd(fw[m]))))
        return np.array(out)

    whole = bands(colored.TABLE_BLOCK)
    assert np.max(np.abs(whole[1:])) < 0.25, whole
    assert abs(whole[0]) < 1.5, whole              # 12 bins of it
    pieces = bands(1 << 15)
    assert pieces[0] < whole[0] - 3.0, (whole, pieces)
    assert np.max(np.abs(pieces[2:])) < 0.25, pieces


def test_step_by_step_draws_the_same_process():
    pll = tabled("spll_100m_8g")
    fs = pll.cfg.fref
    src = pll.cfg.osc.phase_source()
    gen = TablePhaseNoiseGen(src, fs, np.random.default_rng(1), chunk=1 << 12)
    one = np.array([gen.step() for _ in range(3 * (1 << 12) + 5)])
    assert not one[:, 1].any()
    f = np.linspace(fs / (1 << 12), fs / 2, 4000)
    var = trapezoid(gen._increment_psd(f), f)
    assert np.var(one[:, 0]) == pytest.approx(var, rel=0.08)
    # one sample cannot be synthesized from a spectrum: it is zero, not an error
    d1, a1 = TablePhaseNoiseGen(src, fs, np.random.default_rng(1)).steps(1)
    assert d1.shape == a1.shape == (1,) and not d1.any() and not a1.any()


def test_the_oscillator_block_draws_from_the_table_only_when_there_is_one():
    osc = OscConfig(f0=8e9, gain=1e6)
    assert isinstance(Oscillator(osc, 1e8, np.random.default_rng(0)).gen,
                      OscPhaseNoiseGen)
    osc.pn_table = ((1e4, -90.0), (1e5, -112.0), (1e6, -133.0))
    o = Oscillator(osc, 1e8, np.random.default_rng(0))
    assert isinstance(o.gen, TablePhaseNoiseGen)
    ph = o.noise_steps(4096)
    assert ph.shape == (4096,) and np.std(ph) > 0
    assert o.noise_step() != ph[-1]                # and goes on from there
    assert not Oscillator(osc, 1e8, np.random.default_rng(0),
                          noise=False).noise_steps(64).any()


@pytest.mark.parametrize("name", ["cppll_19p2m_4p8g", "spll_100m_8g",
                                  "sspll_19p2m_4p8g", "ilcm_250m_12g"])
def test_a_hump_in_the_table_is_the_same_hump_in_both_domains(name):
    """Two runs of one seed, a table of the triple and the same table with
    +10 dB at 0.03 fref.  What the hump adds to the record, octave by octave
    across it, is what it adds to analyze(): within 0.15 dB on two seeds
    (up to +80 % in a band), and within 0.2 % in the jitter ratio.  One seed
    on both sides, so the draws are the same numbers shaped by two spectra:
    this is not a statistical test.

    The ILCM is read at the reference rate.  Its default record is four
    times oversampled and its jitter includes what the oscillator does
    between injections, which is not analyze()'s figure for the triple
    either (+3 dB on pn_dbchz: 1.0121 in that run, 1.0060 in the model,
    1.0059 at the reference rate)."""
    n = 1 << 17
    kw = {"fine_oversample": 1} if name.startswith("ilcm") else {}
    flat, hump = make_pll(name), make_pll(name)
    flat.cfg.osc.pn_table = own_table(flat)
    hump.cfg.osc.pn_table = humped(hump)
    s0, s1 = flat.simulate(n, seed=3, **kw), hump.simulate(n, seed=3, **kw)
    f = s0.f_psd[1:]
    a0, a1 = flat.analyze(f), hump.analyze(f)
    fc = 0.03 * flat.cfg.fref
    worst, tallest = 0.0, 0.0
    for lo, hi in ((fc / 4, fc / 2), (fc / 2, fc), (fc, 2 * fc), (2 * fc, 4 * fc)):
        m = (f >= lo) & (f < hi)
        run = trapezoid(s1.s_phi_psd[1:][m], f[m]) / trapezoid(s0.s_phi_psd[1:][m], f[m])
        mod = trapezoid(a1.pn_breakdown["total"][m], f[m]) / \
            trapezoid(a0.pn_breakdown["total"][m], f[m])
        worst = max(worst, abs(10 * np.log10(run / mod)))
        tallest = max(tallest, mod)
    assert tallest > 1.08, tallest                  # the hump is there to see
    assert worst < 0.25, worst
    assert s1.jitter_fs / s0.jitter_fs == pytest.approx(
        hump.analyze().jitter_fs / flat.analyze().jitter_fs, rel=0.006)


def test_the_mdll_gets_its_images():
    """The loop that found the missing images.  An MDLL's jitter is what the
    ring accumulates over one period, int S 4 sin^2(pi f/fref) df over all
    f, and 23 % of that is above fref/2 for white FM.  On a table of its
    own triple it must read what the triple reads: 280.9 against 280.8 fs
    (it read 253.5 with nothing folded)."""
    n = 1 << 18
    s0 = make_pll("mdll_150m_2p4g").simulate(n, seed=3)
    s1 = tabled("mdll_150m_2p4g").simulate(n, seed=3)
    assert s1.jitter_fs == pytest.approx(s0.jitter_fs, rel=0.01), (s0.jitter_fs,
                                                                   s1.jitter_fs)


def test_simulate_says_what_the_record_holds(monkeypatch):
    pll = tabled("spll_100m_8g", lo=1e4, hi=10 ** 7.5)
    base = make_pll("spll_100m_8g").simulate(20000, seed=1)
    sim = pll.simulate(20000, seed=1)
    told = [n for n in sim.notes if n not in base.notes]
    assert told == [
        "oscillator noise is read from pn_table (71 points, 1e+04 to 3.16e+07 "
        "Hz); pn_dbchz, pn_foffset, pn_f1f3 and pn_floor_dbchz are not used",
        "pn_table starts at 1e+04 Hz: below that, down to 5e+03 Hz, it is "
        "continued at -29.4 dB/decade, the slope of its lowest 11 points; "
        "not measured",
        "pn_table ends at 3.16e+07 Hz: above that, up to 5e+07 Hz, it is "
        "continued as a floor of -152.2 dBc/Hz plus a 20 dB/decade fall, "
        "fitted to its highest 11 points; not measured",
        "the record carries the table's images from above fref/2, as the "
        "triple's random walk does; its floor (-152.2 dBc/Hz, the part of its "
        "last point that is no longer falling) is held to one band"], told
    assert not [n for n in pll.simulate(20000, seed=1, noise=False).notes
                if "table" in n]
    # a table that ends still falling has no floor to hold
    f = np.logspace(3, 8, 51)
    pll.cfg.osc.pn_table = (f, -60 - 20 * np.log10(f / 1e4))
    assert any("it has no floor to hold to one band" in n
               for n in pll.simulate(20000, seed=1).notes)
    # and a record longer than one synthesis says what is missing from it
    assert not any("at a time" in n for n in pll.simulate(20000, seed=1).notes)
    monkeypatch.setattr(colored, "TABLE_BLOCK", 1 << 13)
    long = [n for n in pll.simulate(20000, seed=1).notes if "at a time" in n]
    assert long == ["the table is synthesized 8192 cycles at a time: below "
                    "fref/8192 = 1.22e+04 Hz it is not in this record"], long


def test_a_table_is_not_flicker_drawn_in_chunks():
    """The flicker-floor boundary and its note are about the triple's 1/f^3
    term, drawn 65536 samples at a time.  A table is not drawn that way, and
    with one the triple's corner is not read -- so neither applies."""
    from pllsim.arch.base import flicker_corner_hz
    plain, tab = make_pll("spll_100m_8g"), tabled("spll_100m_8g")
    assert plain.cfg.osc.pn_f1f3 > 0 and _has_flicker(plain)
    assert not _has_flicker(tab)
    assert flicker_corner_hz(plain.cfg) >= plain.cfg.osc.pn_f1f3
    assert flicker_corner_hz(tab.cfg) == max(tab.cfg.ref_pn_fc, tab.cfg.div_pn_fc or 0.0)


# ----------------------------------------------------------------- the ADPLL
@pytest.mark.parametrize("name", ["adpll_100m_10p05g", "adpll_bb_100m_10p05g"])
def test_the_adpll_refuses_a_table_wherever_one_could_enter(name):
    """Its model of the sampled DCO is built on the Leeson coefficients.
    Without the two guards past the constructor, simulate() ran on the table
    while analyze() stopped inside leeson(): two domains, two oscillators."""
    says = "pn_table is not supported on the ADPLL"
    pll = make_pll(name)
    table = own_table(pll)
    with pytest.raises(ValueError, match=says):
        make_pll(name, {"osc.pn_table": TYPED})
    pll.cfg.osc.pn_table = table
    with pytest.raises(ValueError, match=says):
        pll.analyze()
    with pytest.raises(ValueError, match=says):
        pll.simulate(2000)
    with pytest.raises(ValueError, match=says):
        guiutil.apply_overrides(pll.cfg, {"fref": repr(pll.cfg.fref)})
    pll.cfg.osc.pn_table = None
    assert pll.analyze().jitter_fs == make_pll(name).analyze().jitter_fs


# ------------------------------------------------------- corners and export
@pytest.mark.parametrize("name", ["cppll_19p2m_4p8g", "ilcm_250m_12g",
                                  "mdll_150m_2p4g"])
def test_the_noise_corner_moves_the_table(name):
    """pn_db is the oscillator's noise in a corner.  Applied to the triple
    alone it would leave a tabulated oscillator at nominal in every corner
    and the corner table would not say so."""
    only = corners.Corner(name="pn+3", pn_db=3.0)
    pll = tabled(name)
    before = pll.cfg.osc.table_points_pairs()
    hot = corners.apply_corner(pll, only)
    assert pll.cfg.osc.table_points_pairs() == before          # a copy
    assert hot.cfg.osc.table_points_pairs() == tuple((f, l + 3.0) for f, l in before)
    key = OSC_TERM[name]
    d = 10 * np.log10(hot.analyze().pn_breakdown[key] / pll.analyze().pn_breakdown[key])
    assert np.allclose(d, 3.0, atol=1e-9)
    # the same step the triple takes
    plain = make_pll(name)
    want = corners.apply_corner(plain, only).analyze().jitter_fs / plain.analyze().jitter_fs
    assert hot.analyze().jitter_fs / pll.analyze().jitter_fs == pytest.approx(want, rel=2e-4)
    assert corners.apply_corner(pll, corners.Corner(name="tt")).cfg.osc.pn_table \
        is not None


def test_an_export_of_a_tabulated_loop_says_what_it_leaves_out(tmp_path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        plain = export_mod.export(make_pll("spll_100m_8g"), tmp_path / "a",
                                  flavors=("rnm",))
        tab = export_mod.export(tabled("spll_100m_8g"), tmp_path / "b",
                                flavors=("rnm",))
    assert not [w for w in plain.warnings if "pn_table" in w]
    told = [w for w in tab.warnings if "pn_table" in w]
    assert len(told) == 1 and "these files carry no table" in told[0], tab.warnings
    line = "Flicker the RNM export ignores"
    assert line in (plain.outdir / "README.md").read_text()
    readme = (tab.outdir / "README.md").read_text()
    assert line not in readme and "these files carry no table" in readme


# ------------------------------------------------------ forms and config file
def test_a_typed_table_reaches_the_model_and_comes_back_as_typed():
    pll = make_pll("spll_100m_8g")
    spec = next(s for s in guiutil.enumerate_fields(pll.cfg) if s.path == "osc.pn_table")
    assert (spec.kind, spec.optional, spec.value, spec.unit) == \
        ("tuple", True, None, "Hz, dBc/Hz")
    assert guiutil.fmt_value(spec.value) == ""
    base = pll.analyze().jitter_fs
    # commas, semicolons, brackets and SI prefixes: whatever it was pasted as
    for text in (TYPED, "1e4 -80; 1e5 -105; 1e6 -127; 1e7 -147; 1e8 -155",
                 "(10k, -80), (100k, -105), (1M, -127), (10M, -147), (100M, -155)"):
        p = make_pll("spll_100m_8g", {"osc.pn_table": text})
        assert p.cfg.osc.table_points_pairs() == (
            (1e4, -80.0), (1e5, -105.0), (1e6, -127.0), (1e7, -147.0),
            (1e8, -155.0)), text
    spec = next(s for s in guiutil.enumerate_fields(p.cfg) if s.path == "osc.pn_table")
    assert guiutil.fmt_value(spec.value) == TYPED
    assert p.analyze().jitter_fs != base
    guiutil.apply_overrides(p.cfg, {"osc.pn_table": ""})         # cleared
    assert p.cfg.osc.pn_table is None and p.analyze().jitter_fs == base
    for bad, says in (("10k -80 100k", "3 numbers do not make"),
                      ("10k -80", "2 numbers do not make"),
                      ("-1 -80 10 -90", "offsets must be positive")):
        with pytest.raises(ValueError, match=says):
            make_pll("spll_100m_8g", {"osc.pn_table": bad})


def test_a_config_file_carries_the_table_exactly():
    pll = tabled("spll_100m_8g", lo=1e3, hi=10 ** 8.5, per_decade=3)
    text = guiutil.config_to_json(pll, "spll_100m_8g")
    stored = json.loads(text)["fields"]["osc.pn_table"]
    # columns went in (what a CSV loads as); pairs are what a file holds
    assert stored == [list(p) for p in pll.cfg.osc.table_points_pairs()]
    back, name = guiutil.config_from_json(text)
    assert name == "spll_100m_8g"
    assert back.cfg.osc.table_points_pairs() == pll.cfg.osc.table_points_pairs()
    assert back.analyze().jitter_fs == pll.analyze().jitter_fs
    assert guiutil.config_to_json(back, name) == text
    assert json.loads(guiutil.config_to_json(make_pll("spll_100m_8g"), "spll_100m_8g")
                      )["fields"]["osc.pn_table"] is None
