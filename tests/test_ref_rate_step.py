"""What one filter step per reference period is, loop by loop.

``lf_pulse`` used to decide for its callers that a pulse under 2 % of the
period was an impulse at the start of it.  It no longer does, and each kind
of loop now drives the filter with its own waveform, so that the
reference-rate run is the oversampled run read once a period:

* the sampling loops (SSPLL, SPLL) with their one gm pulse, at its width;
* the charge pump with its two parts -- one source for |dt|, then both for
  t_reset.  Neither an impulse nor one wide pulse is that, and for a while
  the CPPLL kept the impulse; the distances that left are the "was" figures
  below.
"""
import numpy as np
import pytest

from pllsim import presets
from pllsim.blocks.chargepump import cp_segments
from pllsim.blocks.loopfilter import LoopFilter
from pllsim.guiutil import make_pll

SAMPLING = [n for n, mk in presets.ALL_PRESETS.items()
            if type(mk()).__name__ in ("SSPLL", "SPLL")]


def _pull_in(name, m, off, n=3000):
    """Noiseless pull-in from ``off`` Hz away: the output phase at the
    reference instants, less where it settles."""
    p = make_pll(name)
    kw = {} if type(p).__name__ == "CPPLL" else {"fll_enable": False}
    x = np.asarray(p.simulate(n, noise=False, f_start_offset=off, fine_oversample=m,
                              **kw).phase_err_out, dtype=float)
    assert len(x) == n
    return x - x[-1]


def _apart(name, off=2e3):
    a, b = _pull_in(name, 1, off), _pull_in(name, 8, off)
    return np.max(np.abs(a - b)) / np.max(np.abs(b))


@pytest.mark.parametrize("name", SAMPLING)
def test_a_sampling_loop_takes_the_oversampled_step_read_once(name):
    """Measured from 200 kHz off, on three library stacks: 5e-12 to 2.8e-9
    on the eight sampling presets.  With the impulse branch the five SSPLLs
    (pulse 0.3 % to 1.1 % of the period) sat 2e-4 to 1e-3 away; the three
    SPLLs' pulses are wider than 2 % and never took it.

    Why 200 kHz.  This was first written from 2 kHz off with a bound of
    1e-7, on 1e-11..6e-9 measured on one machine, and CI's interpreted leg
    read 1.29e-7 on the Gao preset.  2 kHz moves that loop's phase by 9e-4
    rad and the two engines round their sums differently by about 1e-10 rad
    -- a floor that changes a hundredfold with the numpy / scipy build
    (9e-10, 1.1e-9 and 1.3e-7 on three of them).  The bound was sitting on
    arithmetic noise, not on the step.  A hundred times the excitation puts
    the floor a hundred times lower."""
    assert _apart(name, 2e5) < 1e-6


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "bench_gao09_sspll_55p25m_2p21g"])
def test_and_with_noise_it_is_the_same_record(name):
    """Same seed, plain and 8x: 3e-7 fs apart over 40k periods of a record
    whose own spread is above 100 fs.  They were 0.10 and 0.25 fs apart."""
    r1 = make_pll(name).simulate(60_000, seed=2)
    r8 = make_pll(name).simulate(60_000, seed=2, fine_oversample=8)
    to_fs = 1e15 / (2 * np.pi * r1.f0)
    a, b = r1.phase_err_out[20_000:], r8.phase_err_out[20_000:]
    assert np.std(a - b) * to_fs < 1e-4
    assert np.std(a) * to_fs > 100.0


CHARGE_PUMPS = ["cppll_19p2m_4p8g", "cppll_frac_38p4m_6g",
                "bench_dadalt03_cppll_311m_2p488g"]


@pytest.mark.parametrize("name", CHARGE_PUMPS)
@pytest.mark.parametrize("off", [2e5, 2e7])
def test_the_charge_pump_takes_the_oversampled_step_read_once(name, off):
    """Measured on three library stacks: 2e-12 to 7e-9.  With the net charge
    as an impulse at the start of the period these were 4e-4 to 1e-3 (one
    wide pulse instead: 1.2e-3 on the first preset -- a different
    approximation, not a better one).  2e7 Hz off is far enough for the
    error pulse to fill a good part of the period."""
    assert _apart(name, off) < 1e-6


def test_and_with_noise_the_charge_pump_keeps_the_same_record():
    """Da Dalt's loop, same seed, plain and 8x: 7e-5 to 1.4e-4 fs apart on
    three library stacks; it was 0.255 fs, because at 311 MHz the pump's pulse is a tenth of the period and
    where its charge lands matters most.

    Only this preset, because of what the distance is made of afterwards:
    the CPPLL kernel carries absolute time, and two runs that differ by any
    rounding at all drift 4 to 8 units in the last place of that time apart
    (measured, and it doubles when the time's exponent does).  After 60k
    periods of 52 ns that is ~2e-3 fs -- the size of what the other two
    presets had to lose (6e-3) -- and after 60k of 3.2 ns it is 1e-4."""
    name = "bench_dadalt03_cppll_311m_2p488g"
    r1 = make_pll(name).simulate(60_000, seed=2)
    r8 = make_pll(name).simulate(60_000, seed=2, fine_oversample=8)
    to_fs = 1e15 / (2 * np.pi * r1.f0)
    a, b = r1.phase_err_out[20_000:], r8.phase_err_out[20_000:]
    assert np.std(a - b) * to_fs < 5e-3
    assert np.std(a) * to_fs > 100.0


def _edges_db(x):
    """dBc of the part of a once-per-period record that alternates."""
    x = np.asarray(x, dtype=float)[len(x) // 2:]
    x = x - x.mean()
    return 20 * np.log10(abs(np.mean(x * (-1.0) ** np.arange(len(x)))) / 2)


@pytest.mark.parametrize("name,fine_db,was", [
    ("cppll_19p2m_4p8g", -23.8252, -23.809),
    ("bench_dadalt03_cppll_311m_2p488g", -120.5845, -126.41),
])
def test_the_charge_pumps_half_rate_reading_under_a_doubler(name, fine_db, was):
    """Where the old approximation showed most plainly: the phase at the
    edges alternates at fref/2 under a doubler's duty error, and how far it
    alternates depends on when in the period the charge lands.  The
    reference-rate run now reads what the oversampled one reads, to four
    decimals; with the impulse it read ``was`` (6 dB off on Da Dalt's
    loop)."""
    def run(m):
        p = make_pll(name, {"ref_doubler_duty_err": "0.002"})
        return _edges_db(p.simulate(20_000, seed=1, noise=False,
                                    fine_oversample=m).phase_err_out)
    assert run(4) == pytest.approx(fine_db, abs=1e-3)
    assert run(1) == pytest.approx(run(4), abs=1e-3)
    assert abs(was - fine_db) > 0.01


@pytest.mark.parametrize("name,err,first_order", [
    ("cppll_19p2m_4p8g", 2e-3, True),
    ("cppll_frac_38p4m_6g", 5e-3, False),
    ("bench_dadalt03_cppll_311m_2p488g", 5e-3, True),
])
def test_the_edge_reading_meets_the_model_as_the_duty_error_shrinks(name, err, first_order):
    """The same reading against analyze()'s own picture of the edges,
    a L/(1+L) at z = -1 -- which takes the charge as an impulse, as a linear
    model must.  The pump's error pulse is as wide as the error, so its
    charge lands half that late: a difference of second order, which should
    go as the duty error and vanish with it.  Mismatch and leakage off
    (with them the pump runs on one source while the error keeps its sign,
    and the loop gain is 1 % off: 0.09 dB, in every engine).

    Measured, identical on three library stacks, at 1, 1/10 and 1/100 of
    the duty error: 0.0165 / 0.0017 / 0.0002 dB, 0.0455 / 0.0039 / 0.0013,
    0.4659 / 0.0456 / 0.0045 (Da Dalt's loop).  The fractional-N preset
    stops at 0.001: its modulator is in the record and not in that
    expression.

    The impulse the engine used to take was the expression itself (0.0000
    at any size) on the two narrow-pulse presets, and the one wide pulse it
    took on Da Dalt's loop was 5.6 dB off however small the error.
    """
    def gap(scale):
        pll = make_pll(name, {"ref_doubler_duty_err": repr(err * scale),
                              "cp.mismatch_pct": "0", "cp.leakage_a": "0"})
        c = pll.cfg
        _, dt_pfd = pll._doubler_line(LoopFilter(c.filt, 1 / c.fref), c.osc.gain)
        edges = 2 * np.pi * c.fout * abs(abs(c.ref_doubler_duty_err) / c.fref - dt_pfd)
        run = pll.simulate(40_000, seed=1, noise=False).spurs_fft[c.fref / 2]
        return run - 20 * np.log10(edges / 2)
    full, tenth, hundredth = gap(1.0), gap(0.1), gap(0.01)
    assert abs(hundredth) < 0.01
    assert abs(tenth) < abs(full) and abs(full) > 0.01
    if first_order:
        assert full / tenth == pytest.approx(10.0, rel=0.05)
        assert tenth / hundredth == pytest.approx(10.0, rel=0.05)


@pytest.mark.parametrize("dt", [2e-11, 1e-10, -1e-10])
def test_one_pulse_is_not_the_pumps_waveform(dt):
    """Why the engine takes the two segments.  One step of the stock filter
    under them (drive_fine, exact) and under each one-pulse picture of the
    same charge, measured on the mean the oscillator integrates, as a
    fraction of what the step moves it: the impulse +5e-4 to +9e-4 (early),
    the wide pulse -1.3e-3 to -1.7e-3 (late).  The step the engine uses
    (drive_once) is the first to 1e-12."""
    c = make_pll("cppll_19p2m_4p8g").cfg
    cp, tref, v0 = c.cp, 1 / c.fref, 0.6
    amp, dur = np.empty(2), np.empty(2)
    n = cp_segments(dt, v0, cp.icp, cp.mismatch_pct, 0.0, cp.v_ref, cp.t_reset, 0.0,
                    amp, dur)
    dq = float(amp[:n] @ dur[:n])
    real, imp, wide, once = (LoopFilter(c.filt, tref) for _ in range(4))
    for lf in (real, imp, wide, once):
        lf.reset(v0)
    real.drive_fine([(amp[i], dur[i]) for i in range(n)], 1)
    once.drive_once([(amp[i], dur[i]) for i in range(n)], fixed=cp.t_reset)
    imp.update_impulse(dq)
    wide.update_pulse(dq / (abs(dt) + cp.t_reset), abs(dt) + cp.t_reset)
    moved = real.vmean_fine[0] - v0
    early = (imp.vmean - v0) / moved - 1.0
    late = (wide.vmean - v0) / moved - 1.0
    assert 3e-4 < early < 1.2e-3
    assert -2e-3 < late < -1e-3
    assert abs((once.vmean - v0) / moved - 1.0) < 1e-11
