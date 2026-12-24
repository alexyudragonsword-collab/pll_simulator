"""fit_leeson: a window to fit on, and what the data does around the fit
(issue #107, the part that does not need the table).

A free-running curve with a hump has no Leeson triple.  Fitted over all of
it, the hump is averaged away; fitted below it, the fit extrapolates past
it.  On the issue's example the oscillator's share of the output phase power
comes out 2 dB under or 7 dB over what the curve says, and before this
nothing returned by the fit told the two apart: the caller had to slice the
arrays by hand and got one residual figure for the slice.

Held here:

* no window: the numbers the fit always gave, against a copy of the old
  eight lines;
* ``f_min`` / ``f_max`` fit the points between them and nothing else, and
  the deviation is still reported over everything that was handed in;
* the fit says when the data is not a Leeson shape -- and scatter, at the
  levels an analyzer produces, does not make it say so;
* the estimator's own bias under scatter, as a known figure.
"""
import numpy as np
import pytest
from scipy.integrate import trapezoid
from scipy.optimize import nnls

from pllsim.fit import (
    LEESON_CAVEAT,
    SHAPE_MIN_DB,
    LeesonFit,
    fit_leeson,
    parse_window,
)


def _leeson(f, l1=-110.0, fc=1e5, floor=-155.0):
    s = 2 * 10 ** (l1 / 10) * (1e6 / f) ** 2 * (1 + fc / f) + 2 * 10 ** (floor / 10)
    return 10 * np.log10(s / 2)


def _humped(f, height=2.0, noise_db=0.0, seed=0):
    """The issue's made-up oscillator: Leeson with a hump at 3 MHz, 1 + height
    in power at its top (height 2 = +4.8 dB)."""
    hump = 1 + height * np.exp(-(np.log10(f / 3e6) / 0.3) ** 2)
    l = 10 * np.log10(3e-10 * (1e6 / f) ** 2 * (1 + 4e4 / f) * hump)
    return l + np.random.default_rng(seed).normal(0, noise_db, f.size) if noise_db else l


def _shape_note(q: LeesonFit) -> list[str]:
    return [n for n in q.notes if n.startswith("not a Leeson shape")]


def _old_fit(f, ldbc, pn_foffset=1e6):
    """fit_leeson as it stood at v0.9.7, copied, to compare against."""
    f = np.asarray(f, dtype=float)
    s = 2.0 * 10.0 ** (np.asarray(ldbc) / 10.0)
    basis = np.stack([1.0 / f**3, 1.0 / f**2, np.ones_like(f)], axis=1)
    w = 1.0 / s
    coef, _ = nnls(basis * w[:, None], s * w)
    k3, k2, floor = coef

    def ld(x):
        return 10.0 * np.log10(np.maximum(x, 1e-40) / 2.0)
    return dict(
        pn_dbchz=float(ld(np.array([k2 / pn_foffset**2]))[0]),
        pn_f1f3=float(k3 / k2) if k2 > 0 else 0.0,
        pn_floor_dbchz=float(ld(np.array([floor]))[0]) if floor > 0 else -400.0,
        residual_db_rms=float(np.sqrt(np.mean((ld(basis @ coef) - ld(s)) ** 2))),
        k=(float(k3), float(k2), float(floor)))


# ------------------------------------------------------------- the window
@pytest.mark.parametrize("make", [
    lambda f: _leeson(f), lambda f: _humped(f),
    lambda f: _leeson(f) + np.random.default_rng(3).normal(0, 0.5, f.size)])
def test_without_a_window_it_is_the_fit_it_was(make):
    f = np.logspace(3, 8, 120)
    l = make(f)
    q, old = fit_leeson(f, l), _old_fit(f, l)
    for key, want in old.items():
        assert getattr(q, key) == want, key                    # exactly
    assert (q.f_lo, q.f_hi, q.n_points, q.n_given) == (f[0], f[-1], 120, 120)
    assert (q.outside_db, q.outside_f) == (0.0, 0.0)


@pytest.mark.parametrize("lo,hi", [(None, 1e6), (3e5, None), (3e5, 3e7), (1e4, 1e8)])
def test_a_window_fits_the_points_between_its_ends_and_only_those(lo, hi):
    f = np.logspace(4, 8, 50)
    l = _humped(f)
    m = (f >= (lo or 0)) & (f <= (hi or np.inf))
    q, old = fit_leeson(f, l, f_min=lo, f_max=hi), _old_fit(f[m], l[m])
    for key, want in old.items():
        assert getattr(q, key) == want, key
    assert (q.f_lo, q.f_hi) == (f[m][0], f[m][-1])
    assert (q.n_points, q.n_given) == (int(m.sum()), 50)
    # both ends are inclusive: a limit set on a data point keeps that point
    assert fit_leeson(f, l, f_min=f[10], f_max=f[30]).n_points == 21
    # and the order the rows arrive in is nobody's business
    p = np.random.default_rng(0).permutation(f.size)
    r = fit_leeson(f[p], l[p], f_min=lo, f_max=hi)
    assert r.k == pytest.approx(q.k, rel=1e-9) and r.notes == q.notes


def test_the_deviation_is_reported_over_everything_that_was_given():
    """The issue's second fit: below the hump the triple is exact to 0.1 dB,
    and 30 dB over the data at the far end.  Both figures come back."""
    f = np.logspace(4, 8, 50)
    l = _humped(f)
    q = fit_leeson(f, l, f_max=1e6)
    assert q.residual_db_rms == pytest.approx(0.03, abs=0.01)
    assert abs(q.worst_db) < 0.15 and q.worst_f <= 1e6
    assert q.outside_db == pytest.approx(-30.4, abs=0.1) and q.outside_f == f[-1]
    dev = l - q.ldbc(f)
    out = f > 1e6
    assert q.outside_db == dev[out][np.argmax(np.abs(dev[out]))]
    assert q.worst_db == dev[~out][np.argmax(np.abs(dev[~out]))]
    (note,) = q.notes
    assert note.startswith("fitted on 25 of 50 points, 1e+04 to 9.1e+05 Hz.")
    assert "30.4 dB under the fit (at 1e+08 Hz)" in note
    # a window that keeps every point leaves nothing out and says nothing
    g = np.logspace(3, 8, 60)
    whole = fit_leeson(g, _leeson(g), f_min=1.0)
    assert whole.notes == [] and whole.n_points == whole.n_given == 60


def test_a_window_that_cannot_be_fitted_is_refused():
    f = np.logspace(4, 8, 50)
    l = _humped(f)
    with pytest.raises(ValueError, match="must be below f_max"):
        fit_leeson(f, l, f_min=1e6, f_max=1e6)
    with pytest.raises(ValueError, match="must be below f_max"):
        fit_leeson(f, l, f_min=3e7, f_max=1e6)
    with pytest.raises(ValueError, match="3 of 50 points lie between"):
        fit_leeson(f, l, f_min=f[0], f_max=f[2])
    assert fit_leeson(f, l, f_min=f[0], f_max=f[3]).n_points == 4
    with pytest.raises(ValueError, match="same length"):
        fit_leeson(f, l[:-1])


# ---------------------------------------------------------------- the shape
def test_a_leeson_curve_has_nothing_to_say():
    f = np.logspace(3, 8, 200)
    q = fit_leeson(f, _leeson(f))
    assert q.notes == [] and abs(q.worst_db) < 1e-6
    assert q.ldbc(f) == pytest.approx(_leeson(f), abs=1e-6)


@pytest.mark.parametrize("n", [20, 50, 200])
def test_a_hump_is_said(n):
    """A 3 dB hump on a clean table is reported, at the hump, from five
    points a decade up; a 1 dB one is under what the note is for."""
    f = np.logspace(4, 8, n)
    (note,) = _shape_note(fit_leeson(f, _humped(f, height=1.0)))
    at = float(note.split("Around ")[1].split(" Hz")[0])
    assert 1.5e6 < at < 6e6
    assert "higher than over the rest of the curve" in note
    assert "f_min, f_max" in note and "loop bandwidth" in note
    assert _shape_note(fit_leeson(f, _humped(f, height=0.25))) == []


def test_the_issues_example_says_so():
    f = np.logspace(4, 8, 50)
    q = fit_leeson(f, _humped(f))
    assert q.residual_db_rms == pytest.approx(1.42, abs=0.01)
    assert q.worst_db == pytest.approx(4.29, abs=0.01) and q.worst_f == pytest.approx(2.81e6, rel=0.01)
    (note,) = q.notes
    assert "Around 2.81e+06 Hz it is 4.1 dB higher" in note
    assert f"the threshold for this data is {SHAPE_MIN_DB:.1f} dB" in note


@pytest.mark.parametrize("n", [12, 30, 50, 200, 800])
@pytest.mark.parametrize("sigma,allowed", [(0.3, 0), (0.5, 0), (1.0, 2)])
def test_scatter_is_not_a_shape(n, sigma, allowed):
    """Measured over 400 seeds per cell before these were chosen: none at
    0.3 and 0.5 dB of scatter for any density, at most 1 % at 1 dB.  Here
    60 seeds each."""
    f = np.logspace(3, 8, n)
    said = sum(bool(_shape_note(fit_leeson(
        f, _leeson(f) + np.random.default_rng(seed).normal(0, sigma, n))))
        for seed in range(60))
    assert said <= allowed


@pytest.mark.parametrize("n", [50, 200])
def test_a_hump_is_still_said_through_scatter(n):
    f = np.logspace(4, 8, n)
    said = sum(bool(_shape_note(fit_leeson(f, _humped(f, noise_db=0.5, seed=seed))))
               for seed in range(40))
    assert said == 40


def test_the_fit_reads_low_under_scatter_and_that_is_not_a_shape():
    """A known figure, held so that it is one.  Least squares on the
    relative error sits under log-normal scatter by 1.5 sigma^2 (nepers):
    0.09 dB at 0.5 dB of scatter, 0.35 dB at 1 dB, 1.4 dB at 2 dB.  The
    shape note measures against the curve's own median for this reason --
    a level is not a shape."""
    f = np.logspace(3, 8, 400)
    for sigma, want in ((0.5, -0.086), (1.0, -0.345), (2.0, -1.38)):
        got = np.mean([fit_leeson(f, _leeson(f) + np.random.default_rng(k).normal(0, sigma, f.size)
                                  ).pn_dbchz + 110.0 for k in range(40)])
        assert got == pytest.approx(want, abs=0.05 + 0.03 * sigma)
        assert want == pytest.approx(-1.5 * (sigma * np.log(10) / 10) ** 2 * 10 / np.log(10), abs=2e-3)
    f = np.logspace(3, 8, 800)
    assert not any(_shape_note(fit_leeson(
        f, _leeson(f) + np.random.default_rng(k).normal(0, 2.0, f.size))) for k in range(30))


def test_a_window_with_only_the_flicker_slope_says_the_triple_lost_it():
    """OscConfig holds 1/f^3 noise as a corner on the 1/f^2 term.  A window
    in which only 1/f^3 shows fits k2 = 0, and the triple that comes out
    carries neither -- silently, before this."""
    f = np.logspace(2, 7, 100)
    # close in, a shade steeper than 30 dB/decade (as measured curves are);
    # further out the ordinary 1/f^2 skirt
    l = 10 * np.log10(1e-2 * (1e3 / f) ** 0.15 / f**3 + 1e-6 / f**2)
    q = fit_leeson(f, l, f_max=3e3)
    assert q.k[0] > 0 and q.k[1] == 0.0
    assert q.as_oscconfig_kwargs()["pn_f1f3"] == 0.0 and q.pn_dbchz < -300
    assert [n for n in q.notes if n.startswith("only a 1/f^3 term was found")]
    whole = fit_leeson(f, l)
    assert whole.k[1] > 0 and not [n for n in whole.notes if "only a 1/f^3" in n]


def test_a_window_around_the_loop_bandwidth_is_the_one_to_trust():
    """What the shape note tells the reader to do, measured on the issue's
    example (spll_100m_8g; the oscillator's part of the output is largest at
    2.4 MHz, on the hump).  The oscillator's share of the output phase power,
    fit against table: -2.0 dB fitted over everything, +6.8 dB fitted below
    the hump, -0.3 dB fitted over the decade around where it reaches the
    output."""
    from pllsim.guiutil import make_pll
    f = np.logspace(4, 8, 50)
    l = _humped(f)
    fa = np.logspace(4, 8, 2000)
    table = 2 * 10 ** (np.interp(np.log10(fa), np.log10(f), l) / 10)

    def share(**kw):
        pll = make_pll("spll_100m_8g")
        for key, v in fit_leeson(f, l, **kw).as_oscconfig_kwargs().items():
            setattr(pll.cfg.osc, key, v)
        vco = pll.analyze(fa).pn_breakdown["vco"]
        true = vco * table / pll.cfg.osc.leeson().psd(fa)
        assert 2e6 < fa[np.argmax(true * fa)] < 3e6
        # scipy's: np.trapezoid does not exist on the numpy 1.24 floor
        return 10 * np.log10(trapezoid(vco, fa) / trapezoid(true, fa))

    assert share() == pytest.approx(-1.98, abs=0.05)
    assert share(f_max=1e6) == pytest.approx(6.84, abs=0.05)
    assert share(f_min=1e6, f_max=1e7) == pytest.approx(-0.28, abs=0.05)


# ------------------------------------------------------- what a form shows
def test_the_rows_a_front_end_shows():
    f = np.logspace(4, 8, 50)
    l = _humped(f)
    assert fit_leeson(f, l).deviation_rows() == [
        ("worst deviation in the fit window", "+4.3 dB at 2.81e+06 Hz")]
    assert fit_leeson(f, l, f_max=1e6).deviation_rows() == [
        ("fit window", "1e+04 to 9.1e+05 Hz, 25 of 50 points"),
        ("worst deviation in the fit window", "+0.1 dB at 9.1e+05 Hz"),
        ("worst deviation outside it", "-30.4 dB at 1e+08 Hz")]


def test_the_curve_is_drawn_over_all_the_data_with_its_window_marked():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    f = np.logspace(4, 8, 50)
    l = _humped(f)
    for kw, spans in (({}, 0), ({"f_max": 1e6}, 1)):
        fig, ax = plt.subplots()
        q = fit_leeson(f, l, **kw)
        q.draw(ax, f)
        (line,) = ax.get_lines()
        assert line.get_label() == "Leeson fit"
        assert np.array_equal(line.get_xdata(), f)              # not only the window
        assert np.allclose(line.get_ydata(), q.ldbc(f))
        assert len(ax.patches) == spans
        if spans:
            # axvspan is a Polygon before matplotlib 3.9 and a Rectangle
            # from it; the path through the patch's own transform is both
            (span,) = ax.patches
            x = span.get_patch_transform().transform(span.get_path().vertices)[:, 0]
            assert (x.min(), x.max()) == pytest.approx((q.f_lo, q.f_hi))
        plt.close(fig)


def test_what_a_form_holds_becomes_a_window():
    assert parse_window() == (None, None)
    assert parse_window("", "  ") == (None, None)
    assert parse_window("0", 0) == (None, None)
    assert parse_window("1e6", " 3e7 ") == (1e6, 3e7)
    assert parse_window(2e5, None) == (2e5, None)
    for bad in ("abc", "-1", -1.0, "nan", "inf", "1 MHz"):
        with pytest.raises(ValueError, match="f_min: .* is not a frequency in Hz"):
            parse_window(bad)
    with pytest.raises(ValueError, match="f_max"):
        parse_window("1e6", "x")


def test_the_caveat_is_one_text_in_two_languages():
    zh, en = LEESON_CAVEAT
    assert "环路带宽" in zh and "loop bandwidth" in en
