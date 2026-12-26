"""A pulse that is the same every period makes a step that is built once.

A sampling loop's gm pulse starts and ends at the same two instants in every
reference period; only its charge changes.  The filter is linear, so the
whole period is

    x(t+T) = pa x(t) + pb dq        mean = pc . x(t) + pm dq

with the four coefficients fixed for the run (LoopFilter.pulse_step) and
nothing but multiply-adds left per period (lf_fixed_pulse).  Until this
existed the reference-rate engines evaluated the pulse afresh each period --
two complex exponentials per filter pole, and with a delay the whole
oversampled kernel read once -- which made an interpreted run 2 to 7 times
slower than it had been while a narrow pulse was still an impulse.

What is held here:

* the built step is the pulse: against a matrix exponential of the augmented
  system, which shares no code with it, and against the two kernels the
  engines used to call;
* it conserves charge, which no other check here would notice it lose;
* the engines take it: a reference-rate period calls neither of the kernels
  that evaluate an exponential.

That the *runs* are still the oversampled engine's, read once, is held where
it was: tests/test_ref_rate_step.py and tests/test_pulse_delay.py.
"""
from __future__ import annotations

import numpy as np
import pytest

from pllsim.blocks.loopfilter import (
    LoopFilter,
    lf_drive_fine,
    lf_fixed_pulse,
    lf_pulse,
)
from pllsim.core import jit
from pllsim.guiutil import make_pll
from tests.test_vco_integrates import FILTERS, T

X0 = [0.61, 0.58, 0.57]
DQ = 3e-15


def _brute(design, x0, dq, t0, width, tstep):
    """End state and mean output of one step with a wait, a pulse of the
    charge ``dq`` and the rest of the step free: a matrix exponential of

        d/dt [x, u, w] = [[A, b, 0], [0, 0, 0], [c, 0, 0]] [x, u, w]

    for each of the three stretches.  A, b and c from the filter and nothing
    else: no eigenvectors, no phi-functions."""
    from scipy.linalg import expm
    lf = LoopFilter(design, tstep)
    n = lf.a.shape[0]
    m = np.zeros((n + 2, n + 2))
    m[:n, :n] = lf.a
    m[:n, n] = lf.b
    m[n + 1, :n] = lf.c
    y = np.concatenate([np.asarray(x0, dtype=float), [0.0, 0.0]])
    for dur, cur in ((t0, 0.0), (width, dq / width), (tstep - t0 - width, 0.0)):
        if dur > 0.0:
            y[n] = cur
            y = expm(m * dur) @ y
    return y[:n], y[n + 1] / tstep


def _built(design, x0, dq, t0, width, tstep=T):
    lf = LoopFilter(design, tstep)
    lf.x[:] = x0
    pa, pb, pc, pm = lf.pulse_step(width, t0)
    mean = lf_fixed_pulse(lf.x, pa, pb, pc, pm, dq, lf._tmp)
    return lf.x.copy(), mean


# the stock sampling presets' own widths are 0.003 to 0.08 of the period
SHAPES = [(0.0, 1e-6), (0.0, 0.003), (0.0, 0.019), (0.0, 0.08), (0.0, 0.3), (0.0, 1.0),
          (1e-4, 0.003), (0.05, 0.011), (0.2, 0.3), (0.6, 0.4), (0.9, 0.05)]


@pytest.mark.parametrize("name", list(FILTERS))
@pytest.mark.parametrize("frac0,frac_on", SHAPES)
def test_the_built_step_is_the_pulse(name, frac0, frac_on):
    """Against the matrix exponential, from a state that is not at rest.

    The comparison is of what the step *does* -- the change of state and the
    mean's distance from where the output started -- so that a volt of
    standing control voltage does not hide a wrong millivolt.  Measured on
    three library stacks: 1e-14 to 6e-13 of it on three of the filters, and
    4e-12 to 2e-10 on the one whose fastest pole is 20 ps -- a figure that
    moves fifty-fold with the scipy build, because the Pade exponential is
    the weaker side there.  The bound is set from that spread, not from one
    reading of it."""
    d = FILTERS[name]
    x0 = np.array(X0[:d.order])
    t0, w = frac0 * T, frac_on * T
    x, mean = _built(d, x0, DQ, t0, w)
    x_ref, mean_ref = _brute(d, x0, DQ, t0, w, T)
    scale = np.max(np.abs(x_ref - x0))
    assert scale > 1e-4                                 # the step does something
    assert np.max(np.abs(x - x_ref)) < 1e-7 * scale
    assert abs(mean - mean_ref) < 1e-7 * scale


@pytest.mark.parametrize("name", list(FILTERS))
@pytest.mark.parametrize("frac0,frac_on", SHAPES)
def test_it_is_the_step_the_engines_used_to_evaluate(name, frac0, frac_on):
    """lf_pulse for a pulse from the start of the step, lf_drive_fine read
    once for one that starts late: the two calls the reference-rate engines
    made every period.  Measured, the same on three library stacks:
    2.2e-16 V of state and mean on states of 0.6 V -- one unit in the last
    place -- at every shape but the pulse one-millionth of the period wide,
    where lf_pulse's (e^{wt} - 1) / w is short by the digits |wt| is short
    of 1 and sits 2.8e-14 V away; the built step is the one within 1e-15 V
    of the matrix exponential there."""
    d = FILTERS[name]
    x0 = np.array(X0[:d.order])
    t0, w = frac0 * T, frac_on * T
    x, mean = _built(d, x0, DQ, t0, w)
    lf = LoopFilter(d, T)
    lf.x[:] = x0
    if t0 > 0.0:
        vs, vm = np.empty(1), np.empty(1)
        lf_drive_fine(lf.x, lf._w, lf._v, lf._vinv, lf._vinv_b, T,
                      np.array([0.0, DQ / w]), np.array([t0, w]), 2, 1, 0.0, 0.0,
                      vs, vm, lf._xe0, lf._xe)
        old_mean = vm[0]
    else:
        old_mean = lf_pulse(lf.x, lf._w, lf._v, lf._vinv, lf._vinv_b, DQ / w, w, T,
                            lf._xe)
    tol = 1e-12 if frac_on < 1e-4 else 5e-15
    assert np.max(np.abs(x - lf.x)) < tol
    assert abs(mean - old_mean) < tol


@pytest.mark.parametrize("name", list(FILTERS))
@pytest.mark.parametrize("frac0,frac_on", [(0.0, 0.003), (0.2, 0.3), (0.9, 0.05)])
def test_it_conserves_charge(name, frac0, frac_on):
    """The capacitors hold what they held plus what the pulse delivered.

    The total charge sum(C_i v_i) is the filter's integrator: the resistors
    only move charge between capacitors.  So the capacitances are a left
    eigenvector of the free step with eigenvalue 1, and they read exactly 1
    off the driven column.  This is the property a loop's static phase
    offset rests on, and the comparisons above -- relative to a step of a
    millivolt -- would let a part in 1e7 of it go.  Measured: 2e-14 to
    3e-14 at worst on three library stacks (the filter with a 20 ps pole,
    whose eigenvectors are the least well conditioned)."""
    d = FILTERS[name]
    caps = np.array([d.c1, d.c2, d.c3][:d.order])
    pa, pb, pc, pm = LoopFilter(d, T).pulse_step(frac_on * T, frac0 * T)
    assert caps @ pa == pytest.approx(caps, rel=1e-11)
    assert caps @ pb == pytest.approx(1.0, rel=1e-11)
    # a filter at rest stays at rest, and its mean is where it rests
    assert pa.sum(axis=1) == pytest.approx(np.ones(d.order), rel=1e-11)
    assert pc.sum() == pytest.approx(1.0, rel=1e-11)


@pytest.mark.parametrize("name", list(FILTERS))
def test_zero_width_is_the_impulse(name):
    """Nothing in the step divides by the width but the share of the charge
    delivered, so a pulse of no width is its own limit: the charge as an
    impulse where the pulse would have started.  At the start of the step
    that is update_impulse, which was written from e^{AT} by another route
    (scipy's Pade exponential, and the row LoopFilter.cm).  Measured: 8e-14
    at worst; a femtosecond of width moves it by 2e-8."""
    d = FILTERS[name]
    lf = LoopFilter(d, T)
    pa, pb, pc, pm = lf.pulse_step(0.0, 0.0)
    assert pa == pytest.approx(lf.ad, rel=1e-9, abs=1e-13)
    assert pb == pytest.approx(lf.ad @ lf.b, rel=1e-9)
    assert pm == pytest.approx(lf.cm @ lf.b, rel=1e-9)
    # ... and a pulse one femtosecond wide is one femtosecond from it
    nb = lf.pulse_step(1e-15, 0.0)
    assert nb[1] == pytest.approx(pb, rel=1e-4)
    assert nb[3] == pytest.approx(pm, rel=1e-4)
    # late in the step it is the impulse there: free for t0, the jump, free on
    x, mean = _built(d, X0[:d.order], DQ, 0.3 * T, 0.0)
    a, b = LoopFilter(d, 0.3 * T), LoopFilter(d, 0.7 * T)
    a.x[:] = X0[:d.order]
    a.update_impulse(0.0)
    b.x[:] = a.x
    b.update_impulse(DQ)
    assert x == pytest.approx(b.x, rel=1e-12)
    assert mean == pytest.approx(0.3 * a.vmean + 0.7 * b.vmean, rel=1e-12)


def test_the_mean_is_not_the_value_the_step_ends_on():
    """pm is the charge's share of the period's *mean*.  A pulse late in the
    period has barely moved the mean by the time the period ends, though it
    has moved the output all the way; one at the start has moved both."""
    d = FILTERS["second order"]
    lf = LoopFilter(d, T)
    n = d.order
    late = lf.pulse_step(0.05 * T, 0.9 * T)
    early = lf.pulse_step(0.05 * T, 0.0)
    assert late[1][n - 1] > 0 and early[1][n - 1] > 0
    assert late[3] < 0.1 * late[1][n - 1]           # 7.5 % of the period is left
    assert early[3] > 0.5 * early[1][n - 1]
    assert early[3] > 5 * late[3]


def test_what_would_run_past_the_step_is_not_delivered():
    """The engines never see such a pulse (SamplerConfig.check_fits refuses
    it), but the step has to say what it does with one, and it says what
    lf_drive_fine says: the part that fits."""
    d = FILTERS["second order"]
    caps = np.array([d.c1, d.c2])
    pa, pb, pc, pm = LoopFilter(d, T).pulse_step(0.4 * T, 0.8 * T)
    assert caps @ pb == pytest.approx(0.5, rel=1e-12)
    lf = LoopFilter(d, T)
    lf.x[:] = X0[:2]
    vs, vm = np.empty(1), np.empty(1)
    lf_drive_fine(lf.x, lf._w, lf._v, lf._vinv, lf._vinv_b, T,
                  np.array([0.0, DQ / (0.4 * T)]), np.array([0.8 * T, 0.4 * T]), 2, 1,
                  0.0, 0.0, vs, vm, lf._xe0, lf._xe)
    x, mean = _built(d, X0[:2], DQ, 0.8 * T, 0.4 * T)
    assert np.max(np.abs(x - lf.x)) < 5e-15
    assert abs(mean - vm[0]) < 5e-15


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "spll_100m_8g",
                                  "bench_wu19_spll_frac_52m_6p253g"])
@pytest.mark.parametrize("delay", [0.0, 5e-12])
def test_a_reference_rate_period_evaluates_no_exponential(name, delay, monkeypatch):
    """The engines take the built step: with or without a delay, a
    reference-rate run calls neither lf_pulse nor lf_drive_fine.

    Nothing about the *numbers* says which the engine called -- they agree
    to rounding, which is the point -- so this counts the calls.  It runs
    the kernel's Python twin so that the count is of the same code whether
    or not the kernels are compiled; the oversampled run, which does need
    lf_drive_fine, shows the counter counts."""
    import importlib
    pll = make_pll(name)
    mod = importlib.import_module(type(pll).__module__)
    kname = type(pll).__name__.lower() + "_kernel"
    calls = {"n": 0}

    def counted(*a):
        calls["n"] += 1
        return lf_drive_fine(*a)

    def forbidden(*a):
        calls["n"] += 1
        return lf_pulse(*a)

    monkeypatch.setattr(mod, kname, jit.pure(getattr(mod, kname)))
    monkeypatch.setattr(mod, "lf_drive_fine", counted)
    monkeypatch.setattr(mod, "lf_pulse", forbidden, raising=False)
    pll.cfg.sampler.pulse_delay_s = delay
    pll.simulate(300, seed=1)
    assert calls["n"] == 0
    pll.simulate(300, seed=1, fine_oversample=4)
    assert calls["n"] == 300


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "spll_100m_8g"])
def test_the_engine_builds_the_step_for_where_the_pulse_starts(name):
    """The start handed to pulse_step is the sampler's pulse_start_s(): the
    delay, or later when a kickback needs the room.  A kickback with a
    350 ps lead and no delay asked for still starts the pulse 350 ps late,
    and the reference-rate run has to be the run with that delay spelled
    out (the kickback's own charge is not in a once-per-period record)."""
    def run(**samp):
        p = make_pll(name)
        for k, v in samp.items():
            setattr(p.cfg.sampler, k, v)
        x = np.asarray(p.simulate(3000, noise=False, fll_enable=False,
                                  f_start_offset=2e5).phase_err_out, dtype=float)
        return x - x[-1]
    lead = make_pll(name)
    lead.cfg.sampler.kick_q_c = 1e-18
    lead.cfg.sampler.kick_delay_s = 350e-12
    t0 = lead.cfg.sampler.pulse_start_s()
    assert t0 == pytest.approx(350e-12, rel=0.2)
    kicked = run(kick_q_c=1e-18, kick_delay_s=350e-12)
    spelled = run(pulse_delay_s=t0)
    plain = run()
    pk = np.max(np.abs(plain))
    assert np.max(np.abs(kicked - spelled)) < 1e-9 * pk
    assert np.max(np.abs(kicked - plain)) > 1e-4 * pk
