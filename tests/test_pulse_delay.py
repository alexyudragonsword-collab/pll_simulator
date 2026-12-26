"""The gm pulse starts some time after the sampling instant (issue #108).

Since #99 a sampling loop knows how long its gm pulse is.  It did not know
when the pulse starts: both domains began it at the sample.  One place did
move it -- with a kickback configured, the oversampled engine put the pulse
behind the kickback -- so a charge far too small to matter switched a loop
delay on in the fine run while the reference-rate run and analyze() did not
have it.

What is held here:

* one start time, ``SamplerConfig.pulse_start_s()``, for the linear model
  and both engines; ``kick_delay_s`` keeps the layout the engine always had
  (kickback first, pulse that long after it) and ``pulse_delay_s`` places
  the pair in the period;
* the filter step with a late pulse is exact, against the matrix
  exponential of the same step;
* SSPLL.analyze() with a delay is the sampled loop, against a sum over
  images that shares no code with it; SPLL.analyze() is exp(-s T0) on its
  continuous-time loop;
* each engine's OWN open loop, read from noiseless transients by scaling
  the detector gain, is that loop -- at the reference rate and oversampled;
* a kickback's delay is the same delay in all three places;
* what cannot be modelled is refused, and zero delay lays out the segments
  it always did.

Not held, because it is not true of a sampled loop: "the margin falls by
2 pi f_ugb T0".  That is the continuous-time figure and the SPLL's linear
model has it by construction; the SSPLL's sampled loop loses 60-85 % of it
on the shipped presets, and the image sum says the same.
"""
import numpy as np
import pytest

from pllsim.blocks.loopfilter import LoopFilter, pulse_response
from pllsim.blocks.sampler import (
    SamplerConfig,
    SamplingPD,
    pd_kick_lead,
    pd_pulse_start,
    pd_segments,
)
from pllsim.core.freqresp import FreqResponse, loop_metrics
from pllsim.guiutil import make_pll
from pllsim.validation import compare_domains
from tests.test_vco_integrates import FILTERS, T, _brute_mean

SAMPLING = ["sspll_19p2m_4p8g", "bench_gao09_sspll_55p25m_2p21g", "spll_100m_8g"]


# ------------------------------------------------------------ the start time
def test_without_a_kickback_the_pulse_starts_at_its_delay():
    s = SamplerConfig(pulse_width=500e-12, pulse_delay_s=300e-12)
    assert s.kick_lead_s() == 0.0
    assert s.pulse_start_s() == 300e-12
    assert SamplerConfig(pulse_width=500e-12).pulse_start_s() == 0.0


def test_a_kickback_alone_puts_the_pulse_behind_it():
    """pulse_delay_s = 0 is the layout the engine had before the field:
    kickback at the sampling instant, pulse kick_delay_s later -- and never
    sooner than the tenth of the pulse the kickback is spread over."""
    s = SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=300e-12)
    assert s.kick_lead_s() == 300e-12 == s.pulse_start_s()
    s = SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15)
    assert s.kick_lead_s() == pytest.approx(50e-12) == s.pulse_start_s()
    # the charge is what switches it, not its size: this is the issue's case
    assert SamplerConfig(pulse_width=500e-12, kick_q_c=1e-24,
                         kick_delay_s=300e-12).pulse_start_s() == 300e-12
    assert SamplerConfig(pulse_width=500e-12, kick_q_c=0.0,
                         kick_delay_s=300e-12).pulse_start_s() == 0.0


def test_with_both_the_kickback_keeps_its_lead_over_the_pulse():
    s = SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=300e-12,
                      pulse_delay_s=1e-9)
    assert s.pulse_start_s() == 1e-9
    segs = SamplingPD(s, 1 / 100e6, np.random.default_rng(0), noise=False).segments(2e-15)
    assert [a for a, _ in segs] == pytest.approx([0.0, 1e-15 / 50e-12, 0.0, 2e-15 / 500e-12])
    assert [d for _, d in segs] == pytest.approx([700e-12, 50e-12, 250e-12, 500e-12])
    # the kickback starts kick_delay_s before the pulse does
    assert sum(d for _, d in segs[:1]) == pytest.approx(1e-9 - 300e-12)
    assert sum(d for _, d in segs[:3]) == pytest.approx(s.pulse_start_s())


@pytest.mark.parametrize("q,d", [(0.0, 0.0), (0.0, 300e-12), (1e-15, 0.0),
                                 (1e-15, 20e-12), (1e-15, 300e-12)])
def test_zero_delay_lays_out_the_segments_it_always_did(q, d):
    """Written out, not recomputed: the layout before pulse_delay_s."""
    pw, dq = 500e-12, 2e-15
    amp, dur = np.full(4, np.nan), np.full(4, np.nan)
    n = pd_segments(dq, q, d, 0.0, pw, amp, dur)
    want = []
    if q:
        w = 0.1 * pw
        want.append((q / w, w))
        if d - w > 0:
            want.append((0.0, d - w))
    want.append((dq / pw, pw))
    assert n == len(want)
    assert [(amp[i], dur[i]) for i in range(n)] == want       # exactly
    assert sum(du for _, du in want[:-1]) == pytest.approx(pd_pulse_start(q, d, 0.0, pw))


@pytest.mark.parametrize("q,d,t0", [(0.0, 0.0, 1e-9), (1e-15, 300e-12, 1e-9),
                                    (1e-15, 300e-12, 300e-12), (1e-15, 0.0, 50e-12)])
def test_the_segments_end_their_wait_where_the_start_time_says(q, d, t0):
    """pd_segments and pd_pulse_start are two routines; the engines use one
    each (oversampled, reference rate), so they have to name one instant."""
    pw = 500e-12
    amp, dur = np.empty(4), np.empty(4)
    n = pd_segments(2e-15, q, d, t0, pw, amp, dur)
    assert amp[n - 1] == 2e-15 / pw and dur[n - 1] == pw
    assert float(np.sum(dur[:n - 1])) == pytest.approx(pd_pulse_start(q, d, t0, pw), rel=1e-12)
    assert pd_pulse_start(q, d, t0, pw) == max(t0, pd_kick_lead(q, d, pw))


# --------------------------------------------------------------- refusals
def test_a_delay_shorter_than_the_kickbacks_lead_is_refused():
    """It would do nothing (the pulse cannot start before the kickback has
    landed), and a field that reads correctly and does nothing is this
    project's oldest bug."""
    with pytest.raises(ValueError, match="before the sampling instant"):
        SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=300e-12,
                      pulse_delay_s=100e-12)
    with pytest.raises(ValueError, match="tenth of pulse_width"):
        SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, pulse_delay_s=20e-12)
    with pytest.raises(ValueError, match="cannot be negative"):
        SamplerConfig(pulse_delay_s=-1e-12)
    SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=300e-12,
                  pulse_delay_s=300e-12)                       # equal is fine


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "spll_100m_8g"])
def test_a_pulse_that_leaves_its_period_is_refused(name):
    """By the configuration, and again by analyze() and simulate(): a field
    set on an existing config object never passes through __post_init__."""
    import dataclasses
    p = make_pll(name)
    tref = 1 / p.cfg.fref
    late = tref - 0.5 * p.cfg.sampler.pulse_width
    with pytest.raises(ValueError, match="runs into the next period"):
        dataclasses.replace(p.cfg, sampler=dataclasses.replace(
            p.cfg.sampler, pulse_delay_s=late))
    p.cfg.sampler.pulse_delay_s = late
    with pytest.raises(ValueError, match="runs into the next period"):
        p.analyze()
    with pytest.raises(ValueError, match="runs into the next period"):
        p.simulate(50, noise=False)
    # the kickback's lead counts: it is the same start time
    p = make_pll(name)
    p.cfg.sampler.kick_q_c, p.cfg.sampler.kick_delay_s = 1e-15, late
    with pytest.raises(ValueError, match="runs into the next period"):
        p.simulate(50, noise=False, fine_oversample=4)
    # up to the edge is a pulse like any other
    p = make_pll(name)
    p.cfg.sampler.pulse_delay_s = tref - p.cfg.sampler.pulse_width
    assert np.isfinite(p.analyze().jitter_fs)
    # and the sampler's own refusals are re-read there too
    p = make_pll(name)
    p.cfg.sampler.kick_q_c, p.cfg.sampler.kick_delay_s = 1e-15, 3e-10
    p.cfg.sampler.pulse_delay_s = 1e-10
    with pytest.raises(ValueError, match="before the sampling instant"):
        p.analyze()
    with pytest.raises(ValueError, match="before the sampling instant"):
        p.simulate(50, noise=False)


# ------------------------------------------------------- the filter's step
@pytest.mark.parametrize("name", list(FILTERS))
@pytest.mark.parametrize("frac0,frac_on", [(0.05, 0.003), (0.2, 0.01), (0.2, 0.3),
                                           (0.7, 0.3), (0.5, 0.5)])
@pytest.mark.parametrize("m", [1, 4])
def test_a_late_pulse_is_stepped_exactly(name, frac0, frac_on, m):
    """The step both engines take for a delayed pulse, against the matrix
    exponential of the same three pieces: wait, pulse, rest."""
    d = FILTERS[name]
    x0 = [0.61, 0.58, 0.57][:d.order]
    t0, t_on, dq = frac0 * T, frac_on * T, 3e-15
    cur = dq / t_on
    m_wait, x_wait = _brute_mean(d, x0, 0.0, 0.0, t0)
    m_rest, x_end = _brute_mean(d, x_wait, cur, t_on, T - t0)
    want = (m_wait * t0 + m_rest * (T - t0)) / T
    lf = LoopFilter(d, T)
    lf.x[:] = x0
    lf.drive_fine([(0.0, t0), (cur, t_on)], m)
    assert np.mean(lf.vmean_fine) == pytest.approx(want, rel=2e-10)
    assert lf.x == pytest.approx(x_end, rel=1e-9)


# ------------------------------------------------------- the linear models
def _image_sum(p, f, tau, t0, n_div, images=300):
    """The sampled open loop as a sum over images of
    gain x pulse(tau) x exp(-s t0) x Z(s) x Kvco / s -- continuous-time
    pieces only; the delay is a phase on every image and nothing else."""
    s, lf, g = p.cfg.sampler, LoopFilter(p.cfg.filt, 1 / p.cfg.fref), 0
    for k in range(-images, images + 1):
        fx = f + k * p.cfg.fref
        g = g + (pulse_response(fx, tau) * np.exp(-2j * np.pi * fx * t0)
                 * lf.transimpedance(fx) * p.cfg.osc.gain / (1j * fx))
    return FreqResponse(f, g * s.amp_v * s.gm * tau * p.cfg.fref / n_div)


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "bench_gao09_sspll_55p25m_2p21g",
                                  "bench_markulic16_sspll_40m_10p24g"])
@pytest.mark.parametrize("frac0", [0.006, 0.05, 0.2, 0.5])
def test_sspll_loop_with_a_delay_is_the_sampled_loop(name, frac0):
    p = make_pll(name)
    c, s = p.cfg, p.cfg.sampler
    s.pulse_delay_s = frac0 / c.fref
    f = np.logspace(3, np.log10(0.49 * c.fref), 300)
    mine = p.analyze(f)
    want = _image_sum(p, f, s.pulse_width, s.pulse_delay_s, 1)
    assert np.max(np.abs(mine.ntfs["gol"].h / want.h - 1.0)) < 2e-6
    m = loop_metrics(want)
    assert mine.loop.pm_deg == pytest.approx(m.pm_deg, abs=0.01)
    # and the delay is in it: the same check against the undelayed sum fails
    far = _image_sum(p, f, s.pulse_width, 0.0, 1)
    assert np.max(np.abs(mine.ntfs["gol"].h / far.h - 1.0)) > 50 * 2e-6 * (frac0 / 0.006)


def test_the_impulse_limit_of_the_delayed_transfer():
    """tau -> 0 has its own branch in charge_mean_tf_z; it has to be the
    limit of the pulse branch, and at t0 = 0 the transfer it always was."""
    lf = LoopFilter(FILTERS["ripple pole about one period"], T)
    f = np.logspace(4, np.log10(0.49 / T), 200)
    for t0 in (0.0, 0.2 * T, 0.7 * T):
        lim = lf.charge_mean_tf_z(f, 1e-7 * T, t0)
        assert np.max(np.abs(lf.charge_mean_tf_z(f, 0.0, t0) / lim - 1.0)) < 2e-6
    assert np.array_equal(lf.charge_mean_tf_z(f, 0.3 * T, 0.0),
                          lf.charge_mean_tf_z(f, 0.3 * T))
    assert np.array_equal(lf.charge_mean_tf_z(f, 0.0, 0.0), lf.charge_mean_tf_z(f))


@pytest.mark.parametrize("t0", [0.3e-9, 2e-9, 5e-9])
def test_spll_delay_is_a_delay(t0):
    """SPLL.analyze() is the continuous-time loop: exactly exp(-s T0) on it,
    so exactly 2 pi f_ugb T0 of margin -- and within its usual distance of
    the sampled loop, which loses a little less."""
    f = np.logspace(4, np.log10(4e7), 3000)
    a0 = make_pll("spll_100m_8g").analyze(f)
    p = make_pll("spll_100m_8g")
    p.cfg.sampler.pulse_delay_s = t0
    a = p.analyze(f)
    assert np.allclose(a.ntfs["gol"].h, a0.ntfs["gol"].h * np.exp(-2j * np.pi * f * t0),
                       rtol=1e-12, atol=0.0)
    assert a.loop.f_ugb == pytest.approx(a0.loop.f_ugb, rel=1e-9)
    assert a0.loop.pm_deg - a.loop.pm_deg == pytest.approx(360.0 * a0.loop.f_ugb * t0, abs=2e-3)
    m = loop_metrics(_image_sum(p, f, p.cfg.sampler.pulse_width, t0, p.cfg.n_div, images=60))
    assert a.loop.pm_deg == pytest.approx(m.pm_deg, abs=0.15)


def test_the_sampled_loop_loses_less_margin_than_the_delay_suggests():
    """The figure the issue's acceptance asks for is the continuous-time
    one.  On the SSPLL the delay moves charge between the mean of one period
    and the state of the next, and the loop is read once per period."""
    for name, lo, hi in (("sspll_19p2m_4p8g", 0.55, 0.70),
                         ("bench_gao09_sspll_55p25m_2p21g", 0.60, 0.75)):
        a0 = make_pll(name).analyze().loop
        p = make_pll(name)
        p.cfg.sampler.pulse_delay_s = 2e-9
        drop = a0.pm_deg - p.analyze().loop.pm_deg
        assert lo < drop / (360.0 * a0.f_ugb * 2e-9) < hi


# ---------------------------------------------------------------- engines
def _transient(name, n, m, gm_scale=1.0, offset=2e3, **samp):
    """Noiseless pull-in from a small frequency offset: the output phase at
    the reference instants.  No pedestal, so the offset is the only
    excitation and it enters as the oscillator's free phase does."""
    p = make_pll(name)
    s = p.cfg.sampler
    s.pedestal_v = 0.0
    s.gm *= gm_scale
    for k, v in samp.items():
        setattr(s, k, v)
    x = np.asarray(p.simulate(n, noise=False, fll_enable=False, f_start_offset=offset,
                              fine_oversample=m).phase_err_out, dtype=float)
    assert len(x) == n
    return x - x[-1]


def _dtft(x, f, tref):
    k = np.arange(len(x))
    return np.array([np.sum(x * np.exp(-2j * np.pi * fi * k * tref)) for fi in f])


def _engine_loop(name, n, m, f, eps=0.05, **samp):
    """The engine's own open loop at f.  With X the free phase, a run is
    X / (1 + G) and the same run with the detector gain up by eps is
    X / (1 + (1 + eps) G): their ratio gives G and X drops out."""
    tref = 1 / make_pll(name).cfg.fref
    r = (_dtft(_transient(name, n, m, 1 + eps, **samp), f, tref)
         / _dtft(_transient(name, n, m, **samp), f, tref))
    return (1 - r) / (r * (1 + eps) - 1)


@pytest.mark.parametrize("name,n,tol", [("sspll_19p2m_4p8g", 3000, 1e-4),
                                        ("bench_gao09_sspll_55p25m_2p21g", 3000, 1e-4),
                                        ("spll_100m_8g", 6000, 2e-3)])
@pytest.mark.parametrize("m", [1, 8])
def test_the_engines_loop_has_the_delay(name, n, tol, m):
    """Read from the run, not assumed: the open loop each engine closes with
    a delay of a fifth of a period is the image sum with that delay."""
    p = make_pll(name)
    c = p.cfg
    t0 = 0.2 / c.fref
    f = p.analyze().loop.f_ugb * np.array([0.3, 1.0, 2.5])
    n_div = getattr(c, "n_div", 1)
    got = _engine_loop(name, n, m, f, pulse_delay_s=t0)
    want = _image_sum(p, f, c.sampler.pulse_width, t0, n_div, images=400).h
    assert np.max(np.abs(got / want - 1.0)) < tol
    # the measurement can tell: against the loop without the delay it is
    # out by the delay's whole effect
    without = _image_sum(p, f, c.sampler.pulse_width, 0.0, n_div, images=400).h
    assert np.max(np.abs(got / without - 1.0)) > 20 * tol


@pytest.mark.parametrize("name,n", [("sspll_19p2m_4p8g", 3000), ("spll_100m_8g", 6000)])
def test_the_two_engines_run_the_same_delayed_loop(name, n):
    """The oversampled record at the reference instants is the cycle-rate
    record: with a delay both take the same exact step through the filter.
    (They time the divider edge from differently rounded sums, which is the
    1e-7 left over; the delay itself is 1e-2.)"""
    t0 = 0.2 / make_pll(name).cfg.fref
    a = _transient(name, n, 1, pulse_delay_s=t0)
    b = _transient(name, n, 8, pulse_delay_s=t0)
    assert np.max(np.abs(a - b)) < 1e-5 * np.max(np.abs(a))
    assert np.max(np.abs(a - _transient(name, n, 1))) > 5e-3 * np.max(np.abs(a))


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "bench_gao09_sspll_55p25m_2p21g"])
def test_zero_delay_is_not_a_seam(name):
    """The reference-rate step at zero delay is the delayed step's limit.

    Until lf_pulse lost its impulse branch it was not: a pulse under 2 % of
    the period (0.3 % and 1.1 % on these two presets) was treated as an
    impulse at its start, the delayed step was exact, and the smallest delay
    moved the run by 2.3e-4 / 7.8e-4 of the transient -- the distance the
    oversampled engine, exact throughout, already sat from it.  That was
    held here as a decision (`test_zero_delay_keeps_the_step_it_had`) so
    that no stock number moved the day pulse_delay_s arrived.

    Measured now, from 200 kHz off and on three library stacks: a delay of
    1 ps moves the run by 0.161 / 0.141 of delay x fref, one of 0.1 ps by a
    tenth of that to 1e-4, and the reference-rate run is the oversampled
    one read once a period to 1.3e-9.  (From 2 kHz off the same ratios
    carry a percent of rounding: the transient is then only 1e6 above the
    two engines' arithmetic.  See tests/test_ref_rate_step.py.)"""
    off = 2e5
    zero = _transient(name, 3000, 1, offset=off)
    fine = _transient(name, 3000, 8, offset=off)
    pk = np.max(np.abs(zero))
    assert np.max(np.abs(fine - zero)) / pk < 1e-7
    fref = make_pll(name).cfg.fref
    d12 = np.max(np.abs(_transient(name, 3000, 1, offset=off, pulse_delay_s=1e-12)
                        - zero)) / pk
    d13 = np.max(np.abs(_transient(name, 3000, 1, offset=off, pulse_delay_s=1e-13)
                        - zero)) / pk
    assert 0.1 * 1e-12 * fref < d12 < 0.2 * 1e-12 * fref
    assert d13 == pytest.approx(d12 / 10, rel=0.01)
    # the oversampled engine never had one: 1 fs there is 1 fs' worth
    assert np.max(np.abs(_transient(name, 3000, 8, offset=off, pulse_delay_s=1e-15)
                         - fine)) / pk < 1e-7


@pytest.mark.parametrize("name,n", [("sspll_19p2m_4p8g", 3000), ("spll_100m_8g", 6000)])
def test_a_kickbacks_delay_is_the_same_delay_everywhere(name, n):
    """The issue: kick_q_c = 1e-24 C and kick_delay_s = T0 moved the pulse
    in the oversampled run and nowhere else.  Now it is the delay
    pulse_delay_s = T0 gives -- in analyze(), at the reference rate and
    oversampled -- and the charge itself is too small to see."""
    c = make_pll(name).cfg
    t0 = 0.2 / c.fref
    f = np.logspace(4, np.log10(0.4 * c.fref), 400)

    def loop(**samp):
        p = make_pll(name)
        for k, v in samp.items():
            setattr(p.cfg.sampler, k, v)
        return p.analyze(f).ntfs["gol"].h

    by_kick = loop(kick_q_c=1e-24, kick_delay_s=t0)
    assert np.array_equal(by_kick, loop(pulse_delay_s=t0))
    assert not np.array_equal(by_kick, loop())
    for m in (1, 8):
        ref = _transient(name, n, m, pulse_delay_s=t0)
        kick = _transient(name, n, m, kick_q_c=1e-24, kick_delay_s=t0)
        # at the reference rate the kickback's charge is not in the record
        # at all, so the two are one computation; oversampled, 1e-24 C is a
        # few parts in 1e6 of this transient (it reshuffles the rounding of
        # a 0.5 V state more than it moves it)
        tol = 1e-12 if m == 1 else 1e-4
        assert np.max(np.abs(kick - ref)) <= tol * np.max(np.abs(ref)), m
        assert np.max(np.abs(kick - _transient(name, n, m))) > 5e-3 * np.max(np.abs(ref)), m


def test_a_common_delay_does_not_change_the_kickback_spur():
    """The spur is the doublet's separation.  Moving kickback and pulse
    together moves its phase, not its size -- in the prediction and in the
    oversampled run's own control voltage."""
    base = SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=300e-12)
    late = SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=300e-12,
                         pulse_delay_s=2e-9)
    tref = 1 / 19.2e6
    rng = np.random.default_rng(0)
    i0 = SamplingPD(base, tref, rng, noise=False).ripple_fundamental_a(tref)
    i1 = SamplingPD(late, tref, rng, noise=False).ripple_fundamental_a(tref)
    assert i0 > 0 and i1 == pytest.approx(i0, rel=1e-9)
    wide = SamplerConfig(pulse_width=500e-12, kick_q_c=1e-15, kick_delay_s=600e-12)
    assert SamplingPD(wide, tref, rng, noise=False).ripple_fundamental_a(tref) > 1.3 * i0

    def spur(**samp):
        p = make_pll("sspll_19p2m_4p8g")
        for k, v in samp.items():
            setattr(p.cfg.sampler, k, v)
        return p.analyze().spurs_analytic

    s0 = spur(kick_q_c=1e-15, kick_delay_s=300e-12)
    s1 = spur(kick_q_c=1e-15, kick_delay_s=300e-12, pulse_delay_s=2e-9)
    assert s0 and s0.keys() == s1.keys()
    for k in s0:
        # the loop the ripple goes round has changed by the delay; the
        # ripple has not
        assert s1[k] == pytest.approx(s0[k], abs=0.05)


@pytest.mark.parametrize("name", SAMPLING)
def test_the_export_says_it_leaves_the_delay_out(name, tmp_path):
    from pllsim.export import export
    p = make_pll(name)
    assert not [w for w in export(p, tmp_path / "a", name="x", flavors=("rnm",)).warnings
                if "gm pulse starts" in w]
    p.cfg.sampler.pulse_delay_s = 1e-9
    rep = export(p, tmp_path / "b", name="x", flavors=("rnm",))
    assert [w for w in rep.warnings if "gm pulse starts 1e-09 s" in w]
    assert "gm pulse starts 1e-09 s" in (tmp_path / "b" / "x" / "README.md").read_text()
    # the kickback's lead is the same start time, and is said the same way
    p = make_pll(name)
    p.cfg.sampler.kick_q_c, p.cfg.sampler.kick_delay_s = 1e-15, 3e-10
    assert [w for w in export(p, tmp_path / "c", name="x", flavors=("rnm",)).warnings
            if "gm pulse starts 3e-10 s" in w]


def _total(pll, f):
    return np.asarray(pll.analyze(f).pn_breakdown["total"], dtype=float)


@pytest.mark.sweep
@pytest.mark.parametrize("name,frac0", [("spll_100m_8g", 0.9), ("sspll_19p2m_4p8g", 0.6)])
def test_a_delay_moves_both_domains_together(name, frac0):
    """With noise on, as every other cross-domain pair is held.  The delay
    moves the model's spectrum around the crossover by most of a decibel
    (two on the SSPLL); the run moves with it, so the distance between the
    two domains -- same seed, with and without the delay -- does not.

    Held as a difference because each pair has a standing offset that is
    not the delay's: the top band reads a phase sampled once per edge
    against a continuous model (cairn/cross-domain.md)."""
    p0, p1 = make_pll(name), make_pll(name)
    p1.cfg.sampler.pulse_delay_s = frac0 / p1.cfg.fref
    fu = p0.analyze().loop.f_ugb
    f = np.logspace(np.log10(0.3 * fu), np.log10(3 * fu), 200)
    moved = 10 * np.log10(_total(p1, f) / _total(p0, f))
    assert np.max(np.abs(moved)) > 0.7
    c0 = compare_domains(p0, n_cycles=200_000, seed=1)
    c1 = compare_domains(p1, n_cycles=200_000, seed=1)
    pairs = [(a, b) for a, b in zip(c0.bands, c1.bands, strict=True) if b.f_lo < 3 * fu]
    assert len(pairs) >= 4
    for a, b in pairs:
        assert b.f_lo == pytest.approx(a.f_lo, rel=0.02)
        assert abs(b.err_db - a.err_db) < 0.1, (b.f_lo, b.f_hi)
    assert c1.jitter_sim_fs / c1.jitter_model_fs == pytest.approx(
        c0.jitter_sim_fs / c0.jitter_model_fs, abs=0.005)
    assert c1.jitter_model_fs > 1.04 * c0.jitter_model_fs
