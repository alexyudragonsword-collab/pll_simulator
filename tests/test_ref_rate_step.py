"""What one filter step per reference period is, loop by loop.

``lf_pulse`` used to decide for its callers that a pulse under 2 % of the
period was an impulse at the start of it.  It no longer does, and the two
kinds of loop came out differently:

* the sampling loops (SSPLL, SPLL) drive the filter with one gm pulse, so
  the pulse at its width IS their waveform.  Taking it exactly makes the
  reference-rate run the oversampled run read once a period;
* the charge pump's waveform is two parts -- one source for |dt|, then both
  for t_reset -- and neither an impulse nor one wide pulse is that.  It
  keeps the impulse near lock, and the distance that leaves is held here so
  that it is a decision and not an accident.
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


@pytest.mark.parametrize("name,apart", [
    ("cppll_19p2m_4p8g", 1.44e-3),
    ("cppll_frac_38p4m_6g", 3.92e-4),
    ("bench_dadalt03_cppll_311m_2p488g", 4.84e-4),
])
def test_the_charge_pump_keeps_its_impulse_near_lock(name, apart):
    """A known approximation, held.  The reference-rate charge pump puts its
    net charge at the start of the period (pulses under 2 % of it; one pulse
    of width |dt| + t_reset beyond, which is what Da Dalt's 311 MHz reference
    always takes).  One wide pulse in lock instead reads 1.15e-3 on the
    first row -- a different approximation, not a better one.  The pump's
    own waveform taken once reads 2e-8, 4e-13 and 6e-10: if the engine ever
    does that this goes red and should go with it."""
    assert _apart(name) == pytest.approx(apart, rel=0.05)


def _edges_db(x):
    """dBc of the part of a once-per-period record that alternates."""
    x = np.asarray(x, dtype=float)[len(x) // 2:]
    x = x - x.mean()
    return 20 * np.log10(abs(np.mean(x * (-1.0) ** np.arange(len(x)))) / 2)


def test_the_charge_pumps_half_rate_reading_under_a_doubler():
    """The same approximation where it shows most plainly: the phase at the
    edges alternates at fref/2 under a doubler's duty error, and how far it
    alternates depends on when in the period the charge lands.  -23.809 dBc
    with the impulse against -23.825 from the pump's waveform; one wide
    pulse reads -23.856, twice as far the other way."""
    def run(m):
        p = make_pll("cppll_19p2m_4p8g", {"ref_doubler_duty_err": "0.002"})
        return _edges_db(p.simulate(20_000, seed=1, noise=False,
                                    fine_oversample=m).phase_err_out)
    assert run(4) == pytest.approx(-23.8252, abs=1e-3)
    assert run(1) - run(4) == pytest.approx(0.0164, abs=2e-3)


@pytest.mark.parametrize("dt", [2e-11, 1e-10, -1e-10])
def test_one_pulse_is_not_the_pumps_waveform(dt):
    """One step of the stock filter under the pump's two segments (drive_fine,
    exact) and under each one-pulse picture of the same charge.  Measured on
    the mean the oscillator integrates, as a fraction of what the step moves
    it: the impulse +5e-4 to +9e-4 (early), the wide pulse -1.3e-3 to
    -1.7e-3 (late).  Neither is small against the 1e-9 the sampling loops'
    pulse is good to."""
    c = make_pll("cppll_19p2m_4p8g").cfg
    cp, tref, v0 = c.cp, 1 / c.fref, 0.6
    amp, dur = np.empty(2), np.empty(2)
    n = cp_segments(dt, v0, cp.icp, cp.mismatch_pct, 0.0, cp.v_ref, cp.t_reset, 0.0,
                    amp, dur)
    dq = float(amp[:n] @ dur[:n])
    real, imp, wide = (LoopFilter(c.filt, tref) for _ in range(3))
    for lf in (real, imp, wide):
        lf.reset(v0)
    real.drive_fine([(amp[i], dur[i]) for i in range(n)], 1)
    imp.update_impulse(dq)
    wide.update_pulse(dq / (abs(dt) + cp.t_reset), abs(dt) + cp.t_reset)
    moved = real.vmean_fine[0] - v0
    early = (imp.vmean - v0) / moved - 1.0
    late = (wide.vmean - v0) / moved - 1.0
    assert 3e-4 < early < 1.2e-3
    assert -2e-3 < late < -1e-3
