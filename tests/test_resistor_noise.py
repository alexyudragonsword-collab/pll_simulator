"""The loop filter's resistors, in both domains from one description.

Before this the resistors' thermal noise was in analyze() and in no engine
(finding LFNOISE: 50.9 fs linear against 0.0005 fs in the run, every other
source off), the linear paths were approximations that read 12 % high on a
third-order filter, and the two sampling loops had no path for R3 at all
(finding R3NOISE).  ``LoopFilter`` now owns the source: the exact EMF ->
vctrl transfer for analyze(), and for simulate() the open-loop VCO phase the
same EMFs integrate to, added to the oscillator's.

When this was written "agree" was limited by something older than the fix:
each engine treated *any* oscillator-phase source a few percent to 25 %
differently from its model (findings SSREC and VHOLD), so "resistors only:
run == model" failed for reasons that had nothing to do with resistors, and
the checks below were chosen not to depend on it -- the source against
circuit theory with no loop around it, and through the loop against the
oscillator's own noise in the same engine.  Issue #96 removed both findings
(the oscillator integrates the control voltage), and the plain statement is
now asserted as well: 1.01 / 1.00 / 1.00 where it read 1.12 / 0.74 / 1.05.
"""
import numpy as np
import pytest
from scipy.linalg import expm
from scipy.signal import welch

from pllsim import presets
from pllsim.arch.base import operating_kvco
from pllsim.blocks.loopfilter import RESISTOR_STREAM, FilterDesign, LoopFilter
from pllsim.core.jitter import rms_jitter_fs
from pllsim.core.noise import KB
from pllsim.guiutil import make_pll
from pllsim.validation import compare_domains

REF = ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g", "spll_100m_8g"]
ANALOG = [n for n, mk in presets.ALL_PRESETS.items()
          if type(mk()).__name__ in ("CPPLL", "SSPLL", "SPLL")]

_THIRD = FilterDesign(c1=680e-12, r2=20e3, c2=3.3e-12, r3=2e3, c3=2.2e-12)
FILTERS = {
    "second order": (FilterDesign(c1=680e-12, r2=20e3, c2=3.3e-12), 1 / 19.2e6),
    "third order": (_THIRD, 1 / 19.2e6),
    # |lambda| t from 1e-5 (where the closed forms cancel) to 1e4 (where a
    # block exponential overflows: the first prototype's variances were off
    # by orders of magnitude at 38)
    "poles slow against the step": (_THIRD, 1e-12),
    "poles fast against the step": (_THIRD, 2e-5),
}

# every declared source off, the resistors left
_QUIET = {"osc.pn_dbchz": "-300", "osc.pn_floor_dbchz": "-300", "ref_pn_dbchz": "-300"}
RESISTORS_ONLY = {
    "cppll_19p2m_4p8g": {**_QUIET, "div_pn_dbchz": "-300", "cp.noise_a2hz": "1e-60"},
    "sspll_19p2m_4p8g": {**_QUIET, "sampler.gm_noise_a2hz": "1e-60", "sampler.c_samp": "1"},
    "spll_100m_8g": {**_QUIET, "div_pn_dbchz": "-300", "sampler.gm_noise_a2hz": "1e-60",
                     "sampler.c_samp": "1"},
}
# the oscillator left, every thermal source off through the temperature
# (which is how to silence the resistors without touching the loop)
VCO_ONLY = {
    "cppll_19p2m_4p8g": {"cp.temp_k": "1e-9", "cp.noise_a2hz": "1e-60",
                         "ref_pn_dbchz": "-300", "div_pn_dbchz": "-300"},
    "sspll_19p2m_4p8g": {"sampler.temp_k": "1e-9", "sampler.gm_noise_a2hz": "1e-60",
                         "ref_pn_dbchz": "-300"},
    "spll_100m_8g": {"sampler.temp_k": "1e-9", "sampler.gm_noise_a2hz": "1e-60",
                     "ref_pn_dbchz": "-300", "div_pn_dbchz": "-300"},
}


def _caps(d):
    return np.array([d.c1, d.c2] + ([d.c3] if d.order == 3 else []))


def _preset_filter(name):
    c = presets.ALL_PRESETS[name]().cfg
    return c.filt, 1.0 / c.fref


def _all_filters():
    rest = [n for n in ANALOG if n not in REF]
    return list(FILTERS.items()) + [(n, _preset_filter(n)) for n in REF + rest]


# ------------------------------------------------------------- the circuit
def _nodal(d, f, which):
    """EMF -> vctrl by nodal analysis: nothing shared with the state space."""
    s = 2j * np.pi * f
    y = 1.0 / (d.r2 + 1.0 / (s * d.c1))             # the R2-C1 branch
    if d.order == 2:
        return y / (y + s * d.c2)
    g3 = 1.0 / d.r3
    out = np.empty(f.size, dtype=complex)
    for i in range(f.size):
        a = np.array([[y[i] + s[i] * d.c2 + g3, -g3], [-g3, g3 + s[i] * d.c3]])
        b = np.array([y[i], 0.0]) if which == "r2" else np.array([-g3, g3])
        out[i] = np.linalg.solve(a, b)[1]
    return out


@pytest.mark.parametrize("label", list(FILTERS)[:2])
def test_transfer_is_the_circuits(label):
    d, t = FILTERS[label]
    lf = LoopFilter(d, t)
    names, _, ohms = lf.resistor_inputs()
    assert names == (["r2"] if d.order == 2 else ["r2", "r3"])
    assert ohms == ([d.r2] if d.order == 2 else [d.r2, d.r3])
    f = np.geomspace(1.0, 3e9, 400)
    for nm in names:
        got = lf.resistor_tf(f, nm)
        want = _nodal(d, f, nm)
        # the sign of an EMF is a convention; the phase beyond it is not
        assert np.allclose(got, want, rtol=1e-9) or np.allclose(got, -want, rtol=1e-9), nm
    # far below every pole the capacitors divide the EMF: R2's sits in
    # series with C1, R3's between (C1 + C2) and C3
    ctot = _caps(d).sum()
    assert abs(lf.resistor_tf(np.array([1.0]), "r2")[0]) == pytest.approx(d.c1 / ctot, rel=1e-6)
    if d.order == 3:
        assert abs(lf.resistor_tf(np.array([1.0]), "r3")[0]) == pytest.approx(
            (d.c1 + d.c2) / ctot, rel=1e-6)


@pytest.mark.parametrize("label,ft", _all_filters(), ids=[k for k, _ in _all_filters()])
def test_noise_leaves_the_total_charge_alone(label, ft):
    """Each EMF moves charge between capacitors and creates none, so the
    type-II integrator mode -- the one that never decays -- is not excited.
    A column that broke this would random-walk the control voltage."""
    d, t = ft
    _, g, _ = LoopFilter(d, t).resistor_inputs()
    assert np.allclose(_caps(d) @ g, 0.0, atol=1e-12 * np.abs(g).max() * _caps(d).max())


@pytest.mark.parametrize("label,ft", _all_filters(), ids=[k for k, _ in _all_filters()])
def test_equilibrium_is_equipartition(label, ft):
    """Fluctuation-dissipation, which is the check on the 2kTR and on G at
    once: in equilibrium every capacitor holds kT/2, less the one degree of
    freedom the conserved charge removes -- cov(v) = kT (1/C - 1/Ctot)."""
    d, t = ft
    lf = LoopFilter(d, t)
    decay, _carry, qd, p0 = lf._resistor_step(60e6, 290.0)
    m = decay.size
    assert m == d.order - 1                          # the integrator mode is dropped
    live = np.abs(lf._w.real) > 1e-9 * np.abs(lf._w.real).max()
    v = lf._v.real[:, live]
    caps = _caps(d)
    want = KB * 290.0 * (np.diag(1.0 / caps) - 1.0 / caps.sum())
    assert np.allclose(v @ p0 @ v.T, want, rtol=1e-9, atol=1e-12 * want.max())
    # and one step of the recursion leaves it where it is
    assert np.allclose(decay[:, None] * p0 * decay[None, :] + qd[:m, :m], p0,
                       rtol=1e-9, atol=1e-12 * np.abs(p0).max())


def _brute_force_step(lf, kvco, temp_k):
    """Covariance of [x, theta] over one step by quadrature of the augmented
    matrix exponential: no modes, no closed forms."""
    _, g, ohms = lf.resistor_inputs()
    n = lf.a.shape[0]
    fa = np.zeros((n + 1, n + 1))
    fa[:n, :n] = lf.a
    fa[n, :n] = 2 * np.pi * kvco * lf.c
    qa = np.zeros((n + 1, n + 1))
    qa[:n, :n] = g @ np.diag([2 * KB * temp_k * r for r in ohms]) @ g.T
    xg, wg = np.polynomial.legendre.leggauss(10)
    edges = np.concatenate([[0.0], np.geomspace(lf.tstep * 1e-8, lf.tstep, 120)])
    q = np.zeros_like(qa)
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        for x, w in zip(xg, wg, strict=True):
            e = expm(fa * (0.5 * (hi - lo) * x + 0.5 * (hi + lo)))
            q += 0.5 * (hi - lo) * w * (e @ qa @ e.T)
    return q


@pytest.mark.parametrize("label,ft", _all_filters()[:len(FILTERS) + len(REF)],
                         ids=[k for k, _ in _all_filters()[:len(FILTERS) + len(REF)]])
def test_one_step_is_exact(label, ft):
    d, t = ft
    lf = LoopFilter(d, t)
    _decay, _carry, qd, _p0 = lf._resistor_step(60e6, 290.0)
    n = lf.a.shape[0]
    live = np.abs(lf._w.real) > 1e-9 * np.abs(lf._w.real).max()
    m = int(live.sum())
    lift = np.zeros((n + 1, m + 1))                  # modes -> capacitor voltages
    lift[:n, :m] = lf._v.real[:, live]
    lift[n, m] = 1.0
    got, want = lift @ qd @ lift.T, _brute_force_step(lf, 60e6, 290.0)
    scale = np.sqrt(np.outer(np.diag(want), np.diag(want)))
    assert np.allclose(got / scale, want / scale, atol=1e-8), label
    assert got[n, n] == pytest.approx(want[n, n], rel=1e-8)


def _folded_increment_psd(lf, kvco, temp_k, f, images=120):
    """One-sided PSD of the per-cycle phase increment, as a sampler sees it:
    the continuous control-voltage noise through a one-period average, every
    image folded in."""
    names, _, ohms = lf.resistor_inputs()
    t = lf.tstep
    out = np.zeros(f.size)
    for k in range(-images, images + 1):
        fk = np.abs(f + k / t)
        sv = sum(4 * KB * temp_k * r * np.abs(lf.resistor_tf(fk, nm)) ** 2
                 for nm, r in zip(names, ohms, strict=True))
        out += sv * (2 * np.pi * kvco * t) ** 2 * np.sinc(fk * t) ** 2
    return out


@pytest.mark.parametrize("name", REF)
def test_open_loop_phase_is_the_integral_of_the_voltage(name):
    """No loop: the phase the generator returns against the transfer
    function analyze() uses, which is the whole reason they share a class."""
    d, t = _preset_filter(name)
    lf = LoopFilter(d, t)
    kvco, temp = 60e6, 290.0
    n = 1 << 20
    theta = lf.resistor_phase(n, kvco, temp, np.random.default_rng(11))
    assert theta.shape == (n,)
    inc = np.diff(theta, prepend=0.0)
    # the variance of one increment, three ways
    decay, carry, qd, p0 = lf._resistor_step(kvco, temp)
    exact = carry @ p0 @ carry + qd[-1, -1]
    assert np.var(inc) == pytest.approx(exact, rel=0.01)
    f = np.geomspace(1.0, 4e11, 200_000)
    names, _, ohms = lf.resistor_inputs()
    sv = sum(4 * KB * temp * r * np.abs(lf.resistor_tf(f, nm)) ** 2
             for nm, r in zip(names, ohms, strict=True))
    integrand = sv * (2 * np.pi * kvco * t) ** 2 * np.sinc(f * t) ** 2
    assert float(np.sum(0.5 * (integrand[1:] + integrand[:-1]) * np.diff(f))) == pytest.approx(
        exact, rel=2e-3)
    # and its spectrum, band by band from fs/1000 to Nyquist
    fw, sw = welch(inc, fs=1 / t, nperseg=1 << 14, detrend=False)
    edges = np.geomspace(1 / t / 1000, 0.49 / t, 6)
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        sel = (fw >= lo) & (fw < hi)
        assert sel.sum() >= 8
        want = _folded_increment_psd(lf, kvco, temp, fw[sel])
        assert np.mean(sw[sel]) / np.mean(want) == pytest.approx(1.0, abs=0.05), (lo, hi)


def test_filter_starts_in_equilibrium():
    """A filter started from rest warms up over R2*C1 (260 cycles on the
    stock CPPLL), and postprocess reads a warm-up as 'still settling'."""
    d, t = _preset_filter("cppll_19p2m_4p8g")
    lf = LoopFilter(d, t)
    first = np.array([lf.resistor_phase(64, 60e6, 290.0, np.random.default_rng(s))[0]
                      for s in range(4000)])
    late = np.diff(lf.resistor_phase(200_000, 60e6, 290.0, np.random.default_rng(1)))
    assert np.var(first) == pytest.approx(np.var(late), rel=0.08)


# --------------------------------------------------------------- the loops
@pytest.mark.parametrize("name", REF)
def test_through_the_loop_as_the_oscillators_own_noise(name):
    """The acceptance check.  Resistors alone, run over model, against the
    oscillator alone, run over model, in the same engine: both are phase
    that appears at the VCO and both go through the same loop and the same
    record, so whatever the engine does to one it does to the other.

    And 'run == model', which it was not: 1.12 / 0.74 / 1.05 on these three
    while the engines held the control voltage through each period and the
    SSPLL recorded a phase a period ahead (1.10 / 0.75 / 1.05 for the
    oscillator; findings VHOLD and SSREC).  Now 1.014 / 1.003 / 1.001 for
    the resistors and 1.026 / 1.014 / 1.010 for the oscillator, whose share
    of the upper bands carries the record's own aliasing."""
    def ratio(ov):
        got = [compare_domains(make_pll(name, ov), n_cycles=200_000, seed=s) for s in (1, 2)]
        return float(np.mean([c.jitter_sim_fs / c.jitter_model_fs for c in got]))

    res, vco = ratio(RESISTORS_ONLY[name]), ratio(VCO_ONLY[name])
    assert res == pytest.approx(vco, abs=0.03), (res, vco)
    assert res == pytest.approx(1.0, abs=0.03) and vco == pytest.approx(1.0, abs=0.04)


@pytest.mark.parametrize("name", REF)
def test_every_other_source_off_leaves_the_resistors_in_both_domains(name):
    """What finding LFNOISE was: 50.9 fs against 0.0005 fs."""
    pll = make_pll(name, RESISTORS_ONLY[name])
    ar = pll.analyze()
    parts = {k: rms_jitter_fs(ar.f, v, pll.cfg.fout, *ar.int_band)
             for k, v in ar.pn_breakdown.items() if k != "total"}
    assert sum(v ** 2 for k, v in parts.items() if k.startswith("lf_")) == pytest.approx(
        ar.jitter_fs ** 2, rel=1e-6)
    run = pll.simulate(100_000, seed=1)
    assert 0.6 * ar.jitter_fs < run.jitter_fs < 1.3 * ar.jitter_fs
    assert not [n for n in run.notes if "still settling" in n]
    # and switched off with the rest
    assert make_pll(name, RESISTORS_ONLY[name]).simulate(20_000, noise=False,
                                                         seed=1).jitter_fs < 0.01


@pytest.mark.parametrize("name", REF)
def test_temperature_reaches_the_resistors_in_the_run(name):
    """4x the temperature is 2x the jitter, in both domains.  Before, the
    run did not move at all."""
    field = "cp.temp_k" if name.startswith("cppll") else "sampler.temp_k"
    cold, hot = ({**RESISTORS_ONLY[name], field: t} for t in ("290", "1160"))
    assert make_pll(name, hot).analyze().jitter_fs == pytest.approx(
        2.0 * make_pll(name, cold).analyze().jitter_fs, rel=1e-9)
    a = make_pll(name, cold).simulate(100_000, seed=4).jitter_fs
    b = make_pll(name, hot).simulate(100_000, seed=4).jitter_fs
    assert b == pytest.approx(2.0 * a, rel=1e-4)     # same draws, scaled


@pytest.mark.parametrize("name", REF)
def test_resistors_draw_from_their_own_stream(name, monkeypatch):
    """The run's other draws are untouched by the resistors making theirs,
    so a seed gives the record it gave before plus one source (checked
    against the previous tree when this landed: 22 of 22 runs bit-identical
    with the source silenced)."""
    real = LoopFilter.resistor_phase
    seen = []

    def silent(self, n, kvco, temp, rng):
        seen.append((kvco, temp, rng))
        return np.zeros(n)

    def drawn_then_dropped(self, n, kvco, temp, rng):
        real(self, n, kvco, temp, rng)
        return np.zeros(n)

    monkeypatch.setattr(LoopFilter, "resistor_phase", silent)
    a = make_pll(name).simulate(6000, seed=5)
    monkeypatch.setattr(LoopFilter, "resistor_phase", drawn_then_dropped)
    b = make_pll(name).simulate(6000, seed=5)
    assert np.array_equal(a.phase_err_out, b.phase_err_out)
    monkeypatch.setattr(LoopFilter, "resistor_phase", real)
    c = make_pll(name).simulate(6000, seed=5)
    assert not np.array_equal(a.phase_err_out, c.phase_err_out)
    assert np.array_equal(c.phase_err_out, make_pll(name).simulate(6000, seed=5).phase_err_out)
    # what the engine handed over: the slope where the loop parks, the
    # loop's own temperature, and a generator seeded beside the run's
    cfg = make_pll(name).cfg
    kvco, temp, rng = seen[0]
    assert kvco == operating_kvco(cfg.osc, cfg.fout)[1]
    assert temp == (cfg.cp.temp_k if name.startswith("cppll") else cfg.sampler.temp_k)
    assert rng.standard_normal() == np.random.default_rng([5, RESISTOR_STREAM]).standard_normal()
    monkeypatch.setattr(LoopFilter, "resistor_phase", silent)
    seen.clear()
    make_pll(name).simulate(3000, noise=False, seed=5)
    assert seen == []


@pytest.mark.parametrize("name", REF)
def test_slope_is_the_one_where_the_loop_parks(name):
    """A nonlinear tuning law: the noise goes through the local slope, as
    the loop gain and the oscillator's own path do -- the nominal gain is
    the slope at v = 0, a third lower here."""
    nl = {"osc.nl1": "0.5"}
    pll = make_pll(name, {**RESISTORS_ONLY[name], **nl})
    assert operating_kvco(pll.cfg.osc, pll.cfg.fout)[1] > 1.3 * pll.cfg.osc.gain
    res = compare_domains(pll, n_cycles=200_000, seed=1)
    vco = compare_domains(make_pll(name, {**VCO_ONLY[name], **nl}), n_cycles=200_000, seed=1)
    assert res.jitter_sim_fs / res.jitter_model_fs == pytest.approx(
        vco.jitter_sim_fs / vco.jitter_model_fs, abs=0.04)


@pytest.mark.parametrize("name", REF)
def test_fine_record_carries_it_too(name):
    """fine_oversample spreads the oscillator's increment across the
    sub-steps, and the resistors' with it.  Checked against the same record
    with the resistors cold, and against the cycle-rate run: 43.7 / 39.2 /
    23.5 fs where that reads 44.8 / 41.0 / 23.7.  (Several times higher
    until issue #96 -- finding FINEDIV; the few percent left are the
    straight line the sub-steps draw between edges, finding FINEINTERP.)"""
    field = "cp.temp_k" if name.startswith("cppll") else "sampler.temp_k"

    def fine(temp, m=4):
        kw = {"fine_oversample": m} if m > 1 else {}
        return make_pll(name, {**RESISTORS_ONLY[name], field: temp}).simulate(
            40_000, seed=2, **kw).jitter_fs

    cold, room, hot = fine("1e-9"), fine("290"), fine("1160")
    assert cold < 1.0 and room > 20.0
    assert hot == pytest.approx(2.0 * room, rel=1e-3)
    assert 0.94 < room / fine("290", m=1) < 1.01


# ------------------------------------------------------- the linear budget
def test_every_resistor_has_a_path_in_every_loop():
    """What finding R3NOISE was: lf_r3 in the CPPLL's budget only."""
    for name in ANALOG:
        pll = make_pll(name)
        assert pll.cfg.filt.order == 3
        bd = pll.analyze().pn_breakdown
        assert "lf_r2" in bd and "lf_r3" in bd, name
    for name in REF:
        bd = make_pll(name, {"filt.r3": "0", "filt.c3": "0"}).analyze().pn_breakdown
        assert "lf_r2" in bd and "lf_r3" not in bd, name


@pytest.mark.parametrize("name,total,r2,r3", [
    ("cppll_19p2m_4p8g", 257.15, 42.09, 15.08),
    ("sspll_19p2m_4p8g", 167.52, 38.73, 13.77),
    ("spll_100m_8g", 208.05, 22.47, 8.63)])
def test_linear_budget_numbers(name, total, r2, r3):
    """Pinned, because they are quoted.  Was 258.30 / 152.39 / 207.61 with
    lf_r2 47.73 / 49.68 / 23.68 and the CPPLL's lf_r3 17.80: R2's term read
    the node before R3-C3 as if that pole and its loading were not there,
    and loses 5-12 % to them; on the sampling loops that is almost exactly
    what R3 adds, which is why their totals move 0.04 fs.

    The two sampling loops were 152.43 / 47.09 / 16.16 and 207.65 / 22.43 /
    8.61 until their loop gain took the period mean of the control voltage
    (issue #96): the SSPLL's crossover is at 1.24 MHz, not 0.87."""
    pll = make_pll(name)
    ar = pll.analyze()
    part = {k: rms_jitter_fs(ar.f, ar.pn_breakdown[k], pll.cfg.fout, *ar.int_band)
            for k in ("lf_r2", "lf_r3")}
    assert ar.jitter_fs == pytest.approx(total, abs=0.02)
    assert part["lf_r2"] == pytest.approx(r2, abs=0.02)
    assert part["lf_r3"] == pytest.approx(r3, abs=0.02)


@pytest.mark.parametrize("name", REF)
def test_second_order_filter_runs(name):
    """One resistor, one decaying mode: the shape the reference presets do
    not exercise."""
    ov = {**RESISTORS_ONLY[name], "filt.r3": "0", "filt.c3": "0"}
    pll = make_pll(name, ov)
    assert pll.cfg.filt.order == 2
    cmp = compare_domains(pll, n_cycles=120_000, seed=1)
    ref = compare_domains(make_pll(name, {**VCO_ONLY[name], "filt.r3": "0", "filt.c3": "0"}),
                          n_cycles=120_000, seed=1)
    assert cmp.jitter_sim_fs / cmp.jitter_model_fs == pytest.approx(
        ref.jitter_sim_fs / ref.jitter_model_fs, abs=0.04)
