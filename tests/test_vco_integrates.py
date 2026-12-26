"""An oscillator integrates its control voltage (issue #96).

The three analog engines used to advance the VCO for a whole reference
period at the control voltage the period *ended* on, and the SSPLL's linear
model did the same.  When the ripple pole (R2 C2) is about one period that
end value is well short of the mean: sspll_19p2m_4p8g read its own UGB as
0.87 MHz where the sampled loop has 1.24 MHz, and because both domains made
the same substitution they agreed with each other about it.

What is held here, bottom up:

* the filter's mean output over a step is exact -- against brute-force
  quadrature of the same step, for an impulse, for a pulse, for a pulse that
  fills the period, and inside the step when it is sub-sampled;
* the linear transfer built on it is the sampled loop -- against a sum over
  images that shares no code with it (the one the issue was filed with);
* the engines use it for the detector AND for the record, so a fine record
  is the cycle-rate record resolved further, not a different run;
* pulse_width sets timing as well as gain, in both domains.
"""
import numpy as np
import pytest

from pllsim import presets
from pllsim.blocks.loopfilter import (
    FilterDesign,
    LoopFilter,
    cphi1,
    cphi2,
    pulse_response,
)
from pllsim.core.freqresp import FreqResponse, loop_metrics
from pllsim.guiutil import make_pll
from pllsim.validation import compare_domains

T = 1.0 / 19.2e6
FILTERS = {
    "ripple pole about one period": FilterDesign(c1=680e-12, r2=20e3, c2=2.2e-12,
                                                 r3=2e3, c3=1e-12),
    "second order": FilterDesign(c1=680e-12, r2=20e3, c2=2.2e-12),
    "poles slow against the step": FilterDesign(c1=6.8e-9, r2=20e3, c2=220e-12,
                                                r3=2e3, c3=100e-12),
    "poles fast against the step": FilterDesign(c1=68e-12, r2=2e3, c2=0.22e-12,
                                                r3=200.0, c3=0.1e-12),
}
ANALOG = [n for n, mk in presets.ALL_PRESETS.items()
          if type(mk()).__name__ in ("CPPLL", "SSPLL", "SPLL")]


def _brute_mean(design, x0, i_cp, t_on, tstep):
    """The mean of the output over one step and the state it ends in, from
    the matrix exponential of the system augmented with its own input and
    with the running integral of its output:

        d/dt [x, u, w] = [[A, b, 0], [0, 0, 0], [c, 0, 0]] [x, u, w]

    It takes A, b and c from the filter and nothing else -- no eigenvectors,
    no phi-functions, no branch on the pulse width.  (Quadrature of a finely
    stepped filter was tried first and is only good to 1e-8 on the filter
    whose fastest pole is 20 ps.)"""
    from scipy.linalg import expm
    lf = LoopFilter(design, tstep)
    n = lf.a.shape[0]
    m = np.zeros((n + 2, n + 2))
    m[:n, :n] = lf.a
    m[:n, n] = lf.b
    m[n + 1, :n] = lf.c
    y = np.concatenate([np.asarray(x0, dtype=float), [0.0, 0.0]])
    for dur, cur in ((min(t_on, tstep), i_cp), (tstep - min(t_on, tstep), 0.0)):
        if dur > 0.0:
            y[n] = cur
            y = expm(m * dur) @ y
    return y[n + 1] / tstep, y[:n]


@pytest.mark.parametrize("z", [0.0, 1e-12, 1e-9, 1.1e-8, 1e-6, 1e-3, 0.3, 0.49999,
                               0.50001, 2.0, -1e-9, -1e-5, -0.2, -0.5001, -40.0,
                               -400.0])
def test_phi_functions(z):
    """(e^z - 1)/z and (e^z - 1 - z)/z^2 across both of their branch points,
    against 60-digit arithmetic."""
    from decimal import Decimal, getcontext
    getcontext().prec = 60
    if z == 0.0:
        assert cphi1(0j) == 1.0 and cphi2(0j) == 0.5
        return
    dz = Decimal(z)
    want1 = float((dz.exp() - 1) / dz)
    want2 = float((dz.exp() - 1 - dz) / dz ** 2)
    assert cphi1(complex(z)).real == pytest.approx(want1, rel=4e-15)
    assert cphi2(complex(z)).real == pytest.approx(want2, rel=4e-15)


@pytest.mark.parametrize("name", list(FILTERS))
@pytest.mark.parametrize("frac_on", [0.0, 1e-6, 1e-4, 0.003, 0.019, 0.021, 0.3, 0.9,
                                     1.0])
def test_mean_over_a_step_is_exact(name, frac_on):
    """No pulse, a pulse of any width, a pulse that fills the step -- from a
    state that is not at rest, and by one formula: the widths under 2 % of
    the step used to be handed to the impulse step (charge at t = 0) and
    were checked here against that approximation instead of against the
    pulse.  0.003 and 0.019 are the stock sampling presets' own widths;
    measured, every row is within 5e-14."""
    d = FILTERS[name]
    x0 = [0.61, 0.58, 0.57][:d.order]
    t_on = frac_on * T
    dq = 3e-15
    lf = LoopFilter(d, T)
    lf.x[:] = x0
    lf.update_pulse(dq / t_on if t_on else 0.0, t_on)
    want, x_end = _brute_mean(d, x0, dq / t_on if t_on else 0.0, t_on, T)
    assert lf.x == pytest.approx(x_end, rel=1e-9)
    assert lf.vmean == pytest.approx(want, rel=2e-10)
    # and it is not the value the step ends on -- the old engine's choice
    if name == "ripple pole about one period" and 0 < frac_on < 0.5:
        assert abs(lf.vmean - want) < 1e-3 * abs(lf.vctrl - want)


@pytest.mark.parametrize("name", list(FILTERS))
def test_the_impulse_row_is_the_integral_of_the_free_response(name):
    """LoopFilter.cm against a matrix exponential of the augmented system
    [[A, 0], [C, 0]], whose last row integrates the output."""
    from scipy.linalg import expm
    lf = LoopFilter(FILTERS[name], T)
    n = lf.a.shape[0]
    aug = np.zeros((n + 1, n + 1))
    aug[:n, :n] = lf.a
    aug[n, :n] = lf.c
    want = expm(aug * T)[n, :n] / T
    assert lf.cm == pytest.approx(want, rel=1e-10)
    # a filter at rest at v stays there, so its mean is v
    assert lf.cm.sum() == pytest.approx(1.0, rel=1e-12)


@pytest.mark.parametrize("name", list(FILTERS))
@pytest.mark.parametrize("m", [1, 2, 5, 16])
def test_sub_interval_means_are_exact_and_sum_to_the_steps(name, m):
    """drive_fine's means against quadrature of each sub-interval, with a
    segment boundary inside one of them; and their mean is the whole step's
    whatever m is."""
    d = FILTERS[name]
    x0 = [0.61, 0.58, 0.57][:d.order]
    segs = [(40e-6, 0.013 * T), (0.0, 0.11 * T), (-25e-6, 0.31 * T)]
    lf = LoopFilter(d, T)
    lf.x[:] = x0
    ends = lf.drive_fine(segs, m, i_bias=2e-9, dq_impulse=1e-16)
    got = lf.vmean_fine.copy()
    whole = LoopFilter(d, T)
    whole.x[:] = x0
    whole.drive_fine(segs, 1, i_bias=2e-9, dq_impulse=1e-16)
    assert np.mean(got) == pytest.approx(whole.vmean, rel=1e-12)

    # brute force: split at every segment edge and every sub-interval edge
    cuts = sorted({0.0, T, *np.cumsum([dur for _, dur in segs]),
                   *(T * (k + 1) / m for k in range(m))})

    def current(t):
        acc = 0.0
        for amp, dur in segs:
            if acc <= t < acc + dur:
                return amp + 2e-9
            acc += dur
        return 2e-9

    x = np.asarray(x0) + LoopFilter(d, T).b * 1e-16
    integ = np.zeros(m)
    for lo, hi in zip(cuts[:-1], cuts[1:], strict=True):
        mean, x = _brute_mean(d, x, current(0.5 * (lo + hi)), hi - lo, hi - lo)
        integ[min(int(0.5 * (lo + hi) / T * m), m - 1)] += mean * (hi - lo)
    assert got == pytest.approx(integ * m / T, rel=5e-9)
    assert ends[-1] == pytest.approx(x[-1], rel=1e-9)


SLOW_POLES = {
    1e-7: FilterDesign(c1=1e-6, c2=1e-6, r2=1e6),
    1e-6: FilterDesign(c1=1e-7, c2=1e-7, r2=1e6),
    1e-5: FilterDesign(c1=1e-8, c2=1e-8, r2=1e6, r3=2e3, c3=1e-12),
    1e-4: FilterDesign(c1=1e-9, c2=1e-9, r2=1e6),
}


@pytest.mark.parametrize("wt", list(SLOW_POLES))
@pytest.mark.parametrize("frac_on", [0.0, 0.3, 1.0])
def test_a_pole_far_slower_than_the_step_keeps_its_digits(wt, frac_on):
    """A mode's integral comes free with its state, (x(T) - x(0) - bQ)/w --
    a quotient that is all cancellation when |w|T is small.  Those modes
    take the phi-function form instead.  The four filters above cannot see
    which branch they got (their slowest pole is at |w|T = 0.012, where the
    quotient is still good to 1e-14): moving the 0.5 switch down to 1e-9
    left every other check in this file green.  Measured on the mean here:
    under 1e-15 off as written; with the quotient 2e-11 at |w|T = 1e-7,
    2e-12 at 1e-6, 7e-13 at 1e-5 and nothing at 1e-4 -- which is why the
    tolerance is where it is and why that last row is a control."""
    d = SLOW_POLES[wt]
    x0 = [0.61, 0.58, 0.57][:d.order]
    t_on, dq = frac_on * T, 3e-15
    cur = dq / t_on if t_on else 0.0
    want, _ = _brute_mean(d, x0, cur, t_on, T)
    lf = LoopFilter(d, T)
    assert np.sort(np.abs(lf._w) * T)[1] == pytest.approx(wt, rel=0.05)
    lf.x[:] = x0
    lf.update_pulse(cur, t_on)
    assert lf.vmean == pytest.approx(want, rel=2e-14)
    fine = LoopFilter(d, T)
    fine.x[:] = x0
    fine.drive_fine([(cur, t_on)], 4)
    assert np.mean(fine.vmean_fine) == pytest.approx(want, rel=2e-14)


def _image_sum(p, f, tau, n_div, images=300):
    """The sampled open loop as the sum over images of
    gain x pulse(tau) x Z(s) x Kvco / s -- continuous-time pieces only, no
    state space, no eigenvectors.  This is the computation issue #96 was
    filed with."""
    s, lf, g = p.cfg.sampler, LoopFilter(p.cfg.filt, 1 / p.cfg.fref), 0
    for k in range(-images, images + 1):
        fx = f + k * p.cfg.fref
        g = g + (pulse_response(fx, tau) * lf.transimpedance(fx)
                 * p.cfg.osc.gain / (1j * fx))
    return FreqResponse(f, g * s.amp_v * s.gm * tau * p.cfg.fref / n_div)


@pytest.mark.parametrize("name,tau", [
    ("sspll_19p2m_4p8g", None), ("sspll_19p2m_4p8g", 5e-9),
    ("sspll_19p2m_4p8g", 30e-9), ("bench_gao09_sspll_55p25m_2p21g", None),
    ("bench_markulic16_sspll_40m_10p24g", None)])
def test_sspll_loop_is_the_sampled_loop(name, tau):
    """SSPLL.analyze()'s open loop against the image sum, as a transfer and
    not only at its crossover.  The sum converges like 1/images^2."""
    p = make_pll(name)
    c, s = p.cfg, p.cfg.sampler
    if tau is not None:
        s.gm *= s.pulse_width / tau               # same gain, different timing
        s.pulse_width = tau
    f = np.logspace(3, np.log10(0.49 * c.fref), 300)
    lf = LoopFilter(c.filt, 1 / c.fref)
    z = np.exp(2j * np.pi * f / c.fref)
    mine = (lf.charge_mean_tf_z(f, s.pulse_width) / (z - 1)
            * (s.amp_v * s.gm * s.pulse_width * 2 * np.pi * c.osc.gain / c.fref))
    want = _image_sum(p, f, s.pulse_width, 1)
    assert np.max(np.abs(mine / want.h - 1.0)) < 2e-6
    a, m = p.analyze(f).loop, loop_metrics(want)
    assert a.f_ugb == pytest.approx(m.f_ugb, rel=1e-4)
    assert a.pm_deg == pytest.approx(m.pm_deg, abs=0.01)


def test_shipped_sspll_reads_its_own_bandwidth():
    """The number the issue quotes.  It was 0.87 MHz / 68.4 deg, from the
    voltage each period ended on."""
    a = make_pll("sspll_19p2m_4p8g").analyze().loop
    assert a.f_ugb / 1e6 == pytest.approx(1.244, abs=0.002)
    assert a.pm_deg == pytest.approx(60.8, abs=0.1)
    # the old transfer is still there, and still says what it said
    c = make_pll("sspll_19p2m_4p8g").cfg
    f = np.logspace(4, np.log10(0.4 * c.fref), 2000)
    lf = LoopFilter(c.filt, 1 / c.fref)
    z = np.exp(2j * np.pi * f / c.fref)
    k = c.sampler.amp_v * c.sampler.gm * c.sampler.pulse_width * 2 * np.pi * c.osc.gain / c.fref
    old = loop_metrics(FreqResponse(f, lf.charge_tf_z(f) / (z - 1) * k))
    assert old.f_ugb / 1e6 == pytest.approx(0.869, abs=0.002)


@pytest.mark.parametrize("tau", [0.8e-9, 2e-9, 4e-9])
def test_spll_pulse_width_sets_the_timing(tau):
    """Same gain, wider pulse: the charge arrives later and the margin
    falls.  SPLL.analyze() gave 68.7 deg for all three."""
    p = make_pll("spll_100m_8g")
    s = p.cfg.sampler
    s.gm *= s.pulse_width / tau
    s.pulse_width = tau
    f = np.logspace(4, np.log10(4e7), 3000)
    a, m = p.analyze(f).loop, loop_metrics(_image_sum(p, f, tau, p.cfg.n_div, images=60))
    assert a.pm_deg == pytest.approx(m.pm_deg, abs=0.15)
    assert a.f_ugb == pytest.approx(m.f_ugb, rel=2e-3)


def test_spll_margin_falls_with_the_pulse():
    pm = []
    for tau in (0.8e-9, 2e-9, 4e-9):
        p = make_pll("spll_100m_8g")
        s = p.cfg.sampler
        s.gm *= s.pulse_width / tau
        s.pulse_width = tau
        pm.append(p.analyze(np.logspace(4, np.log10(4e7), 3000)).loop.pm_deg)
    assert pm[0] - pm[2] == pytest.approx(0.8, abs=0.15)
    assert pm[0] > pm[1] > pm[2]


def test_synthesis_hits_its_target_on_the_loop_it_reports():
    """design_sspll_filter solves on the same transfer analyze() reports, so
    a synthesised SSPLL crosses where it was asked to."""
    for name, f_ugb in (("bench_gao09_sspll_55p25m_2p21g", 55.25e6 / 20),
                        ("bench_markulic16_sspll_40m_10p24g", 1.4e6)):
        a = make_pll(name).analyze().loop
        assert a.f_ugb == pytest.approx(f_ugb, rel=5e-3)
        assert a.pm_deg == pytest.approx(60.0, abs=0.3)


# ---------------------------------------------------------------- engines
@pytest.mark.parametrize("name,record_leads", [
    ("cppll_19p2m_4p8g", False), ("spll_100m_8g", False), ("sspll_19p2m_4p8g", True)])
def test_each_step_of_the_record_is_the_frequency_reported(name, record_leads):
    """One frequency per period -- its mean -- moves the loop's phase, the
    record and freq_out alike, so with the noise off a step of the record is
    2 pi (freq_out - fout) Tref exactly, transient included.  (The engines
    carried two: the end-of-period value for the loop and freq_out, and in
    the SSPLL a record advanced on the one just set.)  The SSPLL records the
    phase at the sampling instant, before the period it then reports; the
    divider loops record after it."""
    pll = make_pll(name)
    sim = pll.simulate(3_000, seed=1, noise=False, f_start_offset=2e6)
    f = sim.freq_out[:-1] if record_leads else sim.freq_out[1:]
    step = 2 * np.pi * (f - pll.cfg.fout) / pll.cfg.fref
    assert np.abs(step).max() > 0.05                    # a real transient
    assert np.abs(np.diff(sim.phase_err_out) - step).max() < 1e-9 * np.abs(step).max()


# The checks below run the engines for 60k-200k cycles each: four CPU-minutes
# interpreted, which the 3.11 job (PLLSIM_JIT=0, 45-minute budget) does not
# have.  They ride in the sweep job, compiled; tests/test_kernels.py holds the
# two paths bit-identical for every preset, so nothing is lost by that.
@pytest.mark.sweep
@pytest.mark.parametrize("name,fs", [("cppll_19p2m_4p8g", 0.02), ("sspll_19p2m_4p8g", 1e-4),
                                     ("spll_100m_8g", 1e-2),
                                     ("spll_frac_52m_6p253g", 1e-2)])
def test_a_fine_run_is_the_same_run(name, fs):
    """The cycle-rate record of a fine run against a plain run of the same
    seed.  They were different loops: the fine record integrated every
    sub-sample while the divider edge / sampled phase advanced on the last,
    and with noise on the two drifted apart (81.6 -> 487.3 fs on the CPPLL,
    oscillator only, at 4x).

    Measured now: 6.4e-3 fs on the CPPLL, which is its pulse's own shape --
    the plain run takes the pump's net charge as an impulse near lock
    (tests/test_ref_rate_step.py) -- and 3e-7 / 1e-4 / 2e-4 fs on the three
    sampling loops, whose plain run takes the same pulse the fine one does.
    The SSPLL sat at 0.10 fs while a pulse under 2 % of the period was an
    impulse, and all four were held to 0.2.

    The SPLL's figure is arithmetic, not the step: 5.8e-6 fs on one numpy /
    scipy build and 1.15e-4 on two others.  Its bound is set from the
    larger with room, after a first bound of 1e-4 turned out to sit between
    the two."""
    r1 = make_pll(name).simulate(60_000, seed=2)
    r8 = make_pll(name).simulate(60_000, seed=2, fine_oversample=8)
    to_fs = 1e15 / (2 * np.pi * r1.f0)
    a, b = r1.phase_err_out[20_000:], r8.phase_err_out[20_000:]
    assert np.std(a - b) * to_fs < fs
    assert np.std(a) * to_fs > 50.0


OSC_ONLY = {
    "CPPLL": {"cp.temp_k": "1e-9", "cp.noise_a2hz": "1e-60", "ref_pn_dbchz": "-300",
              "div_pn_dbchz": "-300"},
    "SSPLL": {"sampler.temp_k": "1e-9", "sampler.gm_noise_a2hz": "1e-60",
              "ref_pn_dbchz": "-300"},
    "SPLL": {"sampler.temp_k": "1e-9", "sampler.gm_noise_a2hz": "1e-60",
             "ref_pn_dbchz": "-300", "div_pn_dbchz": "-300"},
}


@pytest.mark.sweep
@pytest.mark.parametrize("name", ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g",
                                  "spll_100m_8g",
                                  "bench_gao09_sspll_55p25m_2p21g"])
def test_the_oscillators_own_noise_agrees_alone(name):
    """Every other source off.  The stock comparison cannot see a loop-gain
    error -- in band it is reference- and pump-dominated, and their
    closed-loop gain is N whatever the loop gain is -- so this is the one
    that could: 1.10 / 0.75 / 1.05 before, on the first three."""
    arch = type(make_pll(name)).__name__
    c = compare_domains(make_pll(name, OSC_ONLY[arch]), n_cycles=200_000, seed=1)
    assert c.jitter_sim_fs / c.jitter_model_fs == pytest.approx(1.0, abs=0.03)
    assert c.worst_db < 0.8


@pytest.mark.sweep
@pytest.mark.parametrize("name", ANALOG)
def test_stock_presets_agree(name):
    """Same-band rms within 2 %, worst band under 1 dB, on all eleven.  The
    range was 0.90-0.96 and up to 1.1 dB."""
    c = compare_domains(make_pll(name), n_cycles=200_000, seed=1)
    assert c.jitter_sim_fs / c.jitter_model_fs == pytest.approx(1.0, abs=0.02)
    assert c.worst_db < 1.0


@pytest.mark.sweep
@pytest.mark.parametrize("tau", [2e-9, 4e-9])
def test_a_wide_pulse_agrees_around_the_crossover(tau):
    """The issue's acceptance: with a pulse that is a noticeable part of the
    period, the two domains agree from 1 to 3 x UGB."""
    p = make_pll("spll_100m_8g")
    s = p.cfg.sampler
    s.gm *= s.pulse_width / tau
    s.pulse_width = tau
    fu = p.analyze().loop.f_ugb
    c = compare_domains(p, n_cycles=200_000, seed=1)
    near = [b.err_db for b in c.bands if b.f_hi > fu and b.f_lo < 3 * fu]
    assert len(near) >= 2
    assert max(abs(d) for d in near) < 0.3
