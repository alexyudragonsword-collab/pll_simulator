"""The charge pump's waveform, taken once a reference period.

The reference-rate CPPLL used to put a period's net charge at its start, as
an impulse.  It now drives the filter with what the pump does -- one source
for |dt|, then both for t_reset, the leakage throughout, the noise charge
at the start -- which is the oversampled engine's step read at the edges.

``lf_drive_once`` is that step.  It is checked here against a matrix
exponential that shares no code with it, against the oversampled kernel at
m = 1, and piece by piece; ``tests/test_ref_rate_step.py`` holds what it
does to a run.
"""
from decimal import Decimal, getcontext

import numpy as np
import pytest
from scipy.linalg import expm

import pllsim.arch.cppll as cppll_mod
from pllsim.blocks.loopfilter import (
    MODE_FIELDS,
    MODE_N,
    FilterDesign,
    LoopFilter,
    late_integral,
)
from pllsim.core import jit
from pllsim.guiutil import make_pll

STOCK = ["cppll_19p2m_4p8g", "cppll_frac_38p4m_6g", "bench_dadalt03_cppll_311m_2p488g"]


def _filters():
    """(label, design, period, pump current, reset width): the three stock
    loops, a second-order filter, and one whose third pole is too fast for
    the reset pulse to be taken from the built table (fixed_segment says
    no and the kernel evaluates it)."""
    out = []
    for name in STOCK:
        c = make_pll(name).cfg
        out.append((name, c.filt, 1.0 / c.fref, c.cp.icp, c.cp.t_reset))
    c = make_pll(STOCK[0]).cfg
    t = 1.0 / c.fref
    out.append(("second_order", FilterDesign(c1=c.filt.c1, r2=c.filt.r2, c2=c.filt.c2),
                t, c.cp.icp, c.cp.t_reset))
    out.append(("fast_third_pole",
                FilterDesign(c1=c.filt.c1, r2=c.filt.r2, c2=c.filt.c2, r3=20.0, c3=5e-14),
                t, c.cp.icp, c.cp.t_reset))
    return out


FILTERS = _filters()
FILTER_IDS = [f[0] for f in FILTERS]

# (label, [(amplitude in pump currents, duration)], durations in seconds or
# as a fraction of the period when given as ("T", x); "R" is the reset width)
SHAPES = [
    ("in_lock", [(1.0, 4e-12), (0.02, "R")]),
    ("in_lock_early", [(-0.97, 3e-13), (0.02, "R")]),
    ("fractional", [(-1.0, 8e-10), (-0.015, "R")]),
    ("pull_in", [(1.0, ("T", 0.3)), (0.02, "R")]),
    ("reset_clipped", [(1.0, ("T", 0.99995)), (0.02, "R")]),
    ("error_fills_the_period", [(1.0, ("T", 1.5)), (0.02, "R")]),
    ("reset_only", [(0.02, "R")]),
    ("error_only", [(1.0, 1e-10)]),
    ("nothing", []),
    ("empty_first_drops_the_second", [(1.0, 0.0), (0.02, "R")]),
]
SHAPE_IDS = [s[0] for s in SHAPES]


def _segments(shape, t, icp, t_reset):
    out = []
    for amp, dur in shape:
        if dur == "R":
            dur = t_reset
        elif isinstance(dur, tuple):
            dur = dur[1] * t
        out.append((amp * icp, float(dur)))
    return out


def _brute(lf, x0, segs, i_bias, dq):
    """The step by matrix exponential of [state, integral of the output, 1],
    one constant-current piece at a time.  Nothing here is lf_drive_once's:
    no modes, no J, scipy's expm."""
    n, t = len(x0), lf.tstep
    x = np.array(x0, dtype=float) + lf.b * dq
    theta = 0.0
    pieces, used = [], 0.0
    for a, d in segs:
        d = min(max(d, 0.0), t - used)
        if d <= 0.0:
            break
        pieces.append((a + i_bias, d))
        used += d
    if used < t:
        pieces.append((i_bias, t - used))
    for a, d in pieces:
        m = np.zeros((n + 2, n + 2))
        m[:n, :n] = lf.a
        m[:n, n + 1] = lf.b * a
        m[n, :n] = lf.c
        y = expm(m * d) @ np.concatenate([x, [theta, 1.0]])
        x, theta = y[:n], y[n]
    return x, theta / t


def _start(lf):
    return 0.6 + 0.03 * np.arange(1, lf.x.shape[0] + 1)


def _tol(label, stock, stiff):
    """A bound relative to the largest voltage in the problem.  The filter
    with a 160 GHz third pole next to a 680 pF capacitor is its own case:
    its modes are 117:1 in scale, a volt goes into them and comes back out
    8e-14 off (60-digit arithmetic: this step 7.8e-14, lf_drive_fine 7e-15,
    scipy's expm 8e-13).  The engine converts once a run, not once a step."""
    return stiff if label == "fast_third_pole" else stock


def _run(filt, t, segs, i_bias, dq, fixed):
    lf = LoopFilter(filt, t)
    lf.x[:] = _start(lf)
    lf.drive_once(segs, i_bias, dq, fixed=fixed)
    return lf


@pytest.mark.parametrize("filt", FILTERS, ids=FILTER_IDS)
@pytest.mark.parametrize("shape", SHAPES, ids=SHAPE_IDS)
@pytest.mark.parametrize("extras", [(0.0, 0.0), (2e-9, 1.5e-16)], ids=["plain", "leak_and_noise"])
def test_the_step_is_the_pumps_waveform(filt, shape, extras):
    """State and mean against the matrix exponential, with the reset pulse
    taken from the built table.  Measured on three library stacks: within
    4.1e-15 of the largest voltage in the problem on the four ordinary
    filters (a pull-in step moves the control node by volts), which is the
    exponential's own rounding; 1.2e-12 to 3.0e-12 on the stiff one, where
    it is scipy's expm that is off (see _tol)."""
    label, design, t, icp, t_reset = filt
    segs = _segments(shape[1], t, icp, t_reset)
    lf = _run(design, t, segs, *extras, fixed=t_reset)
    x0 = _start(lf)
    xb, mb = _brute(lf, x0, segs, *extras)
    scale = max(np.max(np.abs(xb)), np.max(np.abs(x0)))
    tol = _tol(label, 1e-13, 3e-11) * scale
    assert np.max(np.abs(lf.x - xb)) < tol
    assert abs(lf.vmean - mb) < tol


@pytest.mark.parametrize("filt", FILTERS, ids=FILTER_IDS)
@pytest.mark.parametrize("shape", SHAPES, ids=SHAPE_IDS)
def test_it_is_the_oversampled_step_read_once(filt, shape):
    """lf_drive_fine at m = 1 is what the reference-rate engine would have
    to call to take the waveform; this is that step.  Measured on three
    stacks: 4.5e-15 at worst on the ordinary filters, 1.7e-13 on the stiff
    one."""
    label, design, t, icp, t_reset = filt
    segs = _segments(shape[1], t, icp, t_reset)
    once = _run(design, t, segs, 2e-9, 1.5e-16, fixed=t_reset)
    fine = LoopFilter(design, t)
    fine.x[:] = _start(fine)
    fine.drive_fine(segs, 1, 2e-9, 1.5e-16)
    tol = _tol(label, 1e-13, 3e-12) * max(np.max(np.abs(fine.x)), 1.0)
    assert np.max(np.abs(once.x - fine.x)) < tol
    assert abs(once.vmean - fine.vmean) < tol


@pytest.mark.parametrize("filt", FILTERS[:4], ids=FILTER_IDS[:4])
@pytest.mark.parametrize("shape", SHAPES[:7], ids=SHAPE_IDS[:7])
def test_a_built_reset_pulse_is_the_evaluated_one(filt, shape):
    """F(u + h) = F(h) + u G(h) + e^{-lam h} F(u), built once for the reset
    width, against evaluating F at both ends of the pulse every period."""
    _, design, t, icp, t_reset = filt
    segs = _segments(shape[1], t, icp, t_reset)
    built = _run(design, t, segs, 0.0, 0.0, fixed=t_reset)
    plain = _run(design, t, segs, 0.0, 0.0, fixed=None)
    assert LoopFilter(design, t).fixed_segment(t_reset)[0] == t_reset
    scale = max(np.max(np.abs(plain.x)), 1.0)
    assert np.max(np.abs(built.x - plain.x)) < 1e-14 * scale
    assert abs(built.vmean - plain.vmean) < 1e-14 * scale


def test_the_table_is_refused_where_it_could_not_be_carried():
    """e^{-lam h} for a pole a hundred times faster than 1/h is a number
    that should not be multiplied by anything; nor is a "fixed" segment one
    that does not fit in the step.  -1 tells the kernel to evaluate."""
    _, design, t, _, t_reset = FILTERS[FILTER_IDS.index("fast_third_pole")]
    lf = LoopFilter(design, t)
    assert float(np.max(-lf._lam)) * t_reset > 100.0
    assert lf.fixed_segment(t_reset)[0] == -1.0
    ok = LoopFilter(FILTERS[0][1], t)
    assert ok.fixed_segment(t_reset)[0] == t_reset
    for h in (0.0, -1.0, t, 2 * t):
        assert ok.fixed_segment(h)[0] == -1.0


@pytest.mark.parametrize("filt", FILTERS, ids=FILTER_IDS)
@pytest.mark.parametrize("shape", SHAPES, ids=SHAPE_IDS)
def test_charge_is_conserved(filt, shape):
    """Whatever the waveform, the capacitors end the period holding exactly
    the charge that was delivered inside it: the integrator mode, which the
    step moves by the charge and by nothing else."""
    _, design, t, icp, t_reset = filt
    segs = _segments(shape[1], t, icp, t_reset)
    i_bias, dq = 2e-9, 1.5e-16
    lf = _run(design, t, segs, i_bias, dq, fixed=t_reset)
    caps = np.array([design.c1, design.c2] + ([design.c3] if design.order == 3 else []))
    delivered, used = dq + i_bias * t, 0.0
    for a, d in segs:
        d = min(max(d, 0.0), t - used)
        if d <= 0.0:
            break
        delivered += a * d
        used += d
    held = float(caps @ (lf.x - _start(lf)))
    assert held == pytest.approx(delivered, rel=1e-11, abs=1e-12 * float(caps @ _start(lf)))


def test_an_empty_first_segment_drops_the_second():
    """lf_drive_fine stops at the first empty segment, so this does."""
    _, design, t, icp, t_reset = FILTERS[0]
    a = _run(design, t, [(icp, 0.0), (0.02 * icp, t_reset)], 0.0, 0.0, fixed=t_reset)
    b = _run(design, t, [], 0.0, 0.0, fixed=t_reset)
    assert np.array_equal(a.x, b.x) and a.vmean == b.vmean
    c = _run(design, t, [(0.02 * icp, t_reset)], 0.0, 0.0, fixed=t_reset)
    assert abs(c.vmean - b.vmean) > 1e-7


def test_with_nothing_driving_it_is_the_free_step():
    """No segments, no bias: the impulse step with the charge in it."""
    _, design, t, _, _ = FILTERS[0]
    once = _run(design, t, [], 0.0, 3e-15, fixed=None)
    imp = LoopFilter(design, t)
    imp.x[:] = _start(imp)
    imp.update_impulse(3e-15)
    assert np.max(np.abs(once.x - imp.x)) < 1e-14
    assert abs(once.vmean - imp.vmean) < 1e-14


@pytest.mark.parametrize("frac_on", [0.05, 0.3, 0.9])
def test_one_pulse_from_the_start_is_update_pulse(frac_on):
    """A third implementation of the same thing (lf_pulse), where that one
    is good to the last place: a pulse wider than a few percent of the step."""
    _, design, t, icp, _ = FILTERS[0]
    once = _run(design, t, [(icp, frac_on * t)], 0.0, 0.0, fixed=None)
    wide = LoopFilter(design, t)
    wide.x[:] = _start(wide)
    wide.update_pulse(icp, frac_on * t)
    scale = np.max(np.abs(wide.x))
    assert np.max(np.abs(once.x - wide.x)) < 1e-13 * scale
    assert abs(once.vmean - wide.vmean) < 1e-13 * scale


def test_more_than_two_segments_is_refused():
    _, design, t, icp, _ = FILTERS[0]
    lf = LoopFilter(design, t)
    with pytest.raises(ValueError, match="at most two"):
        lf.drive_once([(icp, 1e-10)] * 3)


# --------------------------------------------------------------- the pieces
def _exact_late_integral(lam, u, t):
    """e^{lam T} (e^{-lam u} - 1 + lam u) / lam^2 in 60 digits."""
    getcontext().prec = 60
    lam_d, u_d, t_d = Decimal(lam), Decimal(u), Decimal(t)
    if lam == 0.0:
        return u_d * u_d / 2
    return (lam_d * t_d).exp() * ((-lam_d * u_d).exp() - 1 + lam_d * u_d) / (lam_d * lam_d)


@pytest.mark.parametrize("lam", [0.0, -1.0, -9e6, -3.85e8, -5e9, -1e12])
def test_late_integral_against_sixty_digits(lam):
    """Every range: the six-term polynomial (|lam u| < 4e-3), the series
    (< 0.5), expm1 (< 30) and the two exponentials beyond.

    The bound has |lam T| in it because e^{lam T} is handed in as a double:
    the product lam * T is rounded before it is exponentiated, which is
    worth |lam T| units in the last place of the answer whatever is done
    afterwards (1.4e-15 at |lam T| = 20, 1.2e-14 at 260 -- measured, and
    all of the error there is).  A pole fast enough to underflow e^{lam T}
    gives 0 where the true value is 1e-22000: also right.
    """
    t = 5.2e-8
    ewt = float(np.exp(lam * t))
    scale = max(-lam, 1.0)
    tol = 4e-15 + 1e-16 * abs(lam) * t
    for u in [1e-14, 4e-12, 2e-10, 1e-9, 1e-8, 0.3 * t, 0.99 * t, t, 3.9e-3 / scale,
              4.1e-3 / scale, 0.49 / scale, 0.51 / scale, 2.0 / scale, 29.0 / scale,
              31.0 / scale, 600.0 / scale]:
        if u > t:
            continue
        want = _exact_late_integral(lam, u, t)
        got = late_integral(lam, ewt, u, t)
        if want < Decimal("1e-290"):
            assert 0.0 <= got < 1e-280
            continue
        assert abs(float((Decimal(got) - want) / want)) < tol, (lam, u)


def test_the_modes_are_the_filters():
    """The real basis rebuilds the state matrix, one mode is the integrator
    exactly and the rest decay.  (eigh hands the integrator back as ~1e-10
    of a rad/s; it is put at 0, where conservation of charge has it.)"""
    for _, design, t, _, _ in FILTERS:
        lf = LoopFilter(design, t)
        n = lf.x.shape[0]
        assert np.max(np.abs(lf._vr @ lf._vri - np.eye(n))) < 1e-13
        rebuilt = lf._vr @ np.diag(lf._lam) @ lf._vri
        assert np.max(np.abs(rebuilt - lf.a)) < 1e-12 * np.max(np.abs(lf.a))
        assert np.sum(lf._lam == 0.0) == 1
        assert np.all(lf._lam <= 0.0)
        # and they are the eigenvalues the complex decomposition found
        assert np.allclose(np.sort(lf._lam), np.sort(lf._w.real),
                           rtol=1e-10, atol=1e-9 * np.max(np.abs(lf._w)))


def test_the_packed_table_is_in_the_order_the_kernel_reads():
    """The kernel indexes the table by position.  This is the one place that
    says which position is which, against the arrays they were packed from."""
    _, design, t, _, t_reset = FILTERS[0]
    lf = LoopFilter(design, t)
    _, _, _, mc, h = lf.modal(t_reset)
    n = lf.x.shape[0]
    assert MODE_FIELDS == ("beta", "ewt", "bl", "lam", "jt", "cmy", "smy", "vrow",
                           "fa", "fb", "fe")
    assert MODE_N == 11 and mc.shape == (MODE_N * n,)
    tab = mc.reshape(n, MODE_N)
    _, fa, fb, fe = lf.fixed_segment(t_reset)
    for pos, want in enumerate([lf._beta, lf._ewt, lf._bl, lf._lam, lf._jt, lf._cmy,
                                lf._smy, lf._vrow, fa, fb, fe]):
        assert np.array_equal(tab[:, pos], want), MODE_FIELDS[pos]
    assert h == t_reset
    # each is what its name says
    assert np.allclose(lf._ewt, np.exp(lf._lam * t), rtol=1e-15)
    assert np.allclose(lf._bl, lf._beta * lf._lam, rtol=1e-15)
    assert np.allclose(lf._vr @ lf._beta, lf.b, rtol=1e-12, atol=1e-3)
    assert np.allclose(lf._vrow, lf._vr[n - 1])
    assert np.allclose(lf._cmy @ lf._vri, lf.cm, rtol=1e-11)


# ------------------------------------------------------------ in the engine
@pytest.mark.parametrize("name", STOCK)
def test_a_reference_rate_period_is_one_cheap_step(name, monkeypatch):
    """The point of lf_drive_once is that the waveform costs what the
    impulse did.  Going back to lf_drive_fine at m = 1 would change no
    number in the record and cost ten times as much -- so it is the calls
    that are counted, in the interpreted twin of the kernel."""
    calls = {"once": 0, "fine": 0}
    once, fine = jit.pure(cppll_mod.lf_drive_once), jit.pure(cppll_mod.lf_drive_fine)

    def count_once(*a):
        calls["once"] += 1
        return once(*a)

    def count_fine(*a):
        calls["fine"] += 1
        return fine(*a)

    monkeypatch.setattr(cppll_mod, "cppll_kernel", jit.pure(cppll_mod.cppll_kernel))
    monkeypatch.setattr(cppll_mod, "lf_drive_once", count_once)
    monkeypatch.setattr(cppll_mod, "lf_drive_fine", count_fine)
    make_pll(name).simulate(300, seed=1)
    assert calls == {"once": 300, "fine": 0}
    calls.update(once=0, fine=0)
    make_pll(name).simulate(300, seed=1, fine_oversample=4)
    assert calls == {"once": 0, "fine": 300}


def test_the_engine_builds_the_table_for_its_own_reset_width(monkeypatch):
    """The kernel takes the reset pulse from the table only when its width
    is the one the table was built for; any other width is evaluated and
    gives the same record, so a table built for the wrong width would cost
    time and show nowhere.  Counted: the three modes' late_integral calls
    per period are for the error pulse alone."""
    calls = {"n": 0}
    li = jit.pure(late_integral)

    def count(*a):
        calls["n"] += 1
        return li(*a)

    import pllsim.blocks.loopfilter as lfm
    monkeypatch.setattr(cppll_mod, "cppll_kernel", jit.pure(cppll_mod.cppll_kernel))
    monkeypatch.setattr(cppll_mod, "lf_drive_once", jit.pure(lfm.lf_drive_once))
    p = make_pll(STOCK[0])
    n_modes = LoopFilter(p.cfg.filt, 1 / p.cfg.fref).x.shape[0]
    p.simulate(50, seed=1)                  # builds its tables; not counted
    monkeypatch.setattr(lfm, "late_integral", count)
    calls["n"] = 0
    make_pll(STOCK[0]).simulate(200, seed=1)
    build = n_modes * 2                      # jt and the reset table, once per filter
    per_filter = calls["n"] - 200 * n_modes
    assert 0 <= per_filter <= 6 * build, calls


@pytest.mark.parametrize("name", STOCK)
def test_the_control_voltage_record_is_the_one_the_oversampled_run_ends_each_period_on(name):
    """The state is in mode coordinates for the whole run, and the record is
    read out of it by the kernel.  A stale read -- the voltage the run
    started from, or the period before -- would leave the phase record
    right wherever the pump does not depend on the control voltage and this
    one wrong.  Measured 2e-11 to 2e-9 of the transient."""
    def ctrl(m):
        r = make_pll(name).simulate(3000, noise=False, f_start_offset=2e5,
                                    fine_oversample=m)
        return np.asarray(r.ctrl, dtype=float)
    a, b = ctrl(1), ctrl(8)
    assert len(a) == len(b) == 3000
    moved = np.max(np.abs(b - b[-1]))
    assert moved > 1e-4
    assert np.max(np.abs(a - b)) < 1e-6 * moved


def test_the_filter_is_handed_back_in_volts(monkeypatch):
    """A kernel leaves block state in the arrays it was given.  This one
    works in mode coordinates, so it has to put the capacitor voltages back
    when it is done: the filter object ends the run on the voltage the
    record ends on, and with its three capacitors where the oversampled run
    leaves them."""
    made = []

    class Kept(LoopFilter):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            made.append(self)

    monkeypatch.setattr(cppll_mod, "LoopFilter", Kept)
    ends = {}
    for m in (1, 8):
        made.clear()
        r = make_pll(STOCK[0]).simulate(2000, noise=False, f_start_offset=2e5,
                                        fine_oversample=m)
        lf = made[-1]
        assert lf.x[-1] == pytest.approx(float(r.ctrl[-1]), rel=1e-13)
        ends[m] = lf.x.copy()
    assert np.max(np.abs(ends[1] - ends[8])) < 1e-9
    assert np.ptp(ends[1]) > 0.0 or ends[1][0] != 0.0
