"""The tuning law's nonlinearity, in the linear model of all three analog
loops (dial audit, NL).

``osc.nl1`` / ``osc.nl2`` changed simulate() on the SSPLL and SPLL and left
analyze() exactly where it was: those two used ``OscConfig.gain`` -- the slope
at v = 0 -- as the loop's Kvco, where the CPPLL had always taken the slope at
the voltage the loop parks at.  They do the same now, through one helper
(``arch.base.operating_kvco``).

The same audit line read "a stable 69-degree loop for one that does not lock
in the time domain".  That half was a second defect, and not an instability:
both engines *started* the loop at the linear estimate (fout - f0)/gain, which
a nonlinear law puts gain*nl1*v^2 off frequency -- 400 MHz at nl1 = 0.5 on
spll_100m_8g -- and an even band bank puts half a band step off.  Started at
``OscConfig.v_for(fout)``, as the CPPLL is, that loop locks and agrees.
"""
import numpy as np
import pytest

from pllsim.arch.base import operating_kvco
from pllsim.guiutil import make_pll

ANALOG = ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g", "spll_100m_8g"]
NEW = ANALOG[1:]


def _tangent(name, ov):
    """The same loop with a *linear* law of the local slope through the
    operating point -- what a small signal sees."""
    p = make_pll(name, ov)
    o = p.cfg.osc
    v = o.v_for(p.cfg.fout)
    k = o.kvco_at(v)
    q = make_pll(name)
    q.cfg.osc.gain = k
    q.cfg.osc.f0 = p.cfg.fout - k * v
    return q


@pytest.mark.parametrize("name", NEW)
@pytest.mark.parametrize("ov", [{"osc.nl1": "0.1"}, {"osc.nl1": "0.5"},
                                {"osc.nl2": "0.05"},
                                {"osc.nl1": "0.2", "osc.nl2": "-0.03"}])
def test_linear_model_is_the_tangent_loops(name, ov):
    a = make_pll(name, ov).analyze()
    t = _tangent(name, ov).analyze()
    assert a.jitter_fs == pytest.approx(t.jitter_fs, rel=1e-9)
    assert a.loop.f_ugb == pytest.approx(t.loop.f_ugb, rel=1e-9)
    assert a.loop.pm_deg == pytest.approx(t.loop.pm_deg, rel=1e-9)
    stock = make_pll(name).analyze()
    assert abs(a.loop.f_ugb / stock.loop.f_ugb - 1.0) > 0.05


@pytest.mark.parametrize("name,ugb_khz,pm", [
    ("sspll_19p2m_4p8g", 1849.2, 49.9), ("spll_100m_8g", 2301.9, 58.7)])
def test_loop_at_nl1_half(name, ugb_khz, pm):
    """Kvco at the operating point x1.63 / x1.73; before, UGB and margin
    stayed at the stock values (1244 kHz / 60.8 deg and 1437 kHz / 68.5 deg
    now).  The SSPLL row read 1335.8 kHz / 59.2 deg, off a stock 869 kHz /
    68.4 deg, while its loop gain was built on the control voltage at the end
    of the period rather than its mean over it."""
    a = make_pll(name, {"osc.nl1": "0.5"}).analyze()
    assert a.loop.f_ugb / 1e3 == pytest.approx(ugb_khz, rel=2e-3)
    assert a.loop.pm_deg == pytest.approx(pm, abs=0.1)
    assert [n for n in a.notes if n.startswith("Kvco at v_op=")]


@pytest.mark.parametrize("name", ANALOG)
def test_no_nonlinearity_no_note_and_the_nominal_gain(name):
    p = make_pll(name)
    v, k, notes = operating_kvco(p.cfg.osc, p.cfg.fout)
    assert k == p.cfg.osc.gain and notes == []
    assert v == (p.cfg.fout - p.cfg.osc.f0) / p.cfg.osc.gain


@pytest.mark.parametrize("name,stock_ratio", [
    ("sspll_19p2m_4p8g", 0.995), ("spll_100m_8g", 1.004)])
def test_run_follows_the_model_as_the_stock_loop_does(name, stock_ratio):
    """simulate()/analyze() jitter at nl1 = 0.5 against the same ratio with a
    linear law (120k cycles, seed 1: SSPLL 0.996 vs 0.995, SPLL 1.000 vs
    1.004).  With the nominal gain in analyze() the ratios were 1.054 and --
    for a loop that never locked -- 165.  (0.924 vs 0.919 and 0.951 vs 0.955
    while the engines held the control voltage: the stock ratios themselves
    were the hold.)"""
    p = make_pll(name, {"osc.nl1": "0.5"})
    s = p.simulate(120_000, seed=1)
    assert s.lock_time_s is not None
    assert not [n for n in s.notes if "never reached" in n]
    assert s.jitter_fs / p.analyze().jitter_fs == pytest.approx(stock_ratio, abs=0.03)


@pytest.mark.parametrize("name", NEW)
@pytest.mark.parametrize("ov,off_before", [
    ({"osc.nl1": "0.5"}, None),
    ({"osc.n_bands": "4", "osc.band_step_hz": "4e7"}, -2e7)])
def test_run_starts_on_frequency(name, ov, off_before):
    """The first recorded frequency, with no band search to move it."""
    p = make_pll(name, ov)
    s = p.simulate(4_000, seed=1, noise=False, band_select=False)
    assert abs(s.freq_out[0] - p.cfg.fout) < 1e3
    if off_before is not None:
        o = p.cfg.osc
        linear = (p.cfg.fout - o.f0) / o.gain
        assert o.gain * (o.v_for(p.cfg.fout) - linear) == pytest.approx(-off_before)


@pytest.mark.parametrize("name", ANALOG)
def test_a_law_that_cannot_reach_fout_says_so(name):
    """nl1 = -0.3: the law turns over below fout, v_for finds no real root
    and returns the linear estimate, and analyze() reported a healthy loop
    (PM 68-78 deg) with nothing but a Kvco figure while simulate() never
    locked.  All three, the CPPLL included."""
    p = make_pll(name, {"osc.nl1": "-0.3"})
    notes = p.analyze().notes
    assert [n for n in notes if "never reaches fout" in n]
    for ok in ({"osc.nl1": "0.5"}, {"osc.nl2": "0.05"}, {}):
        assert not [n for n in make_pll(name, ok).analyze().notes
                    if "never reaches fout" in n]
    o = p.cfg.osc
    v = np.linspace(-5, 5, 20001)
    assert np.max(o.f0 + o.gain * v * (1 + o.nl1 * v)) < p.cfg.fout
