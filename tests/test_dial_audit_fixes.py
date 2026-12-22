"""Regressions for what the one-notch dial audit found and PR A fixed.

Each was a silence: an output that should have said something and did not,
or an input that was taken and dropped (and, once, one that was refused
and should not have been).  docs/roadmap.md carried them as findings DIV0,
OPTS, MDLLNL, RAIL and FREERR until they were fixed here;
the audit itself (tests/test_field_dial.py) now holds the fixed behaviour
as ordinary declarations.  No stock preset's numbers move: all of these
act only on configurations or options no preset uses.
"""
from __future__ import annotations

import numpy as np
import pytest

from pllsim import presets
from pllsim.guiutil import make_pll


# ------------------------------------------------------------------- DIV0
def test_a_noise_free_run_that_settles_exactly_gets_its_note():
    """The late half's increment spread is exactly 0, the early half's is
    not: the 'still settling' note used to raise ZeroDivisionError building
    its own ratio."""
    # 6000 cycles: with the oscillator integrating the ripple this loop takes
    # until ~cycle 4500 to stop moving in the last bit (it was 4000 cycles,
    # which now ends 7407x apart instead of at zero); from 12000 there is no
    # transient left in the window and no note at all
    sim = make_pll("sspll_19p2m_4p8g", {"fref": "9.6M"}).simulate(6000, seed=1, noise=False)
    note = next(n for n in sim.notes if n.startswith("still settling"))
    assert "exactly zero in the second" in note and "x larger" not in note


def test_the_ordinary_settling_note_keeps_its_ratio():
    """A noisy transient still reports how many times larger."""
    from pllsim.core.engine import postprocess
    from pllsim.core.results import SimResult
    rng = np.random.default_rng(0)
    n = 8000
    ph = np.cumsum(rng.standard_normal(n) * np.where(np.arange(n) < 4000, 5e-3, 1e-3))
    sim = SimResult(fs=1e8, f0=1e10, t=np.arange(n) / 1e8, phase_err_out=ph,
                    freq_out=np.full(n, 1e10), ctrl=np.zeros(n))
    note = next(x for x in postprocess(sim, settle_frac=0.0).notes
                if x.startswith("still settling"))
    assert "x larger in the first half" in note


# ------------------------------------------------------------------- OPTS
@pytest.mark.parametrize("preset", ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g", "spll_100m_8g"])
def test_dtc_options_need_a_dtc(preset):
    with pytest.raises(TypeError, match="dtc_gain_init_error needs a DTC"):
        make_pll(preset).simulate(2000, seed=1, dtc_gain_init_error=0.05)
    with pytest.raises(TypeError, match="dtc_gain_drift needs a DTC"):
        make_pll(preset).simulate(2000, seed=1, dtc_gain_drift=np.linspace(0, 0.03, 2000))
    # "not given" stays accepted: 0 and None are what every caller passes
    make_pll(preset).simulate(2000, seed=1, dtc_gain_init_error=0.0, dtc_gain_drift=None)


@pytest.mark.parametrize("preset", ["cppll_frac_38p4m_6g", "sspll_frac_19p2m_4p806g",
                                    "spll_frac_52m_6p253g"])
def test_dtc_options_still_work_with_a_dtc(preset):
    a = make_pll(preset).simulate(4000, seed=1)
    b = make_pll(preset).simulate(4000, seed=1, dtc_gain_init_error=0.05)
    assert not np.array_equal(a.phase_err_out, b.phase_err_out)


def test_the_ilcm_takes_supply_pushing_through_its_config():
    """ILCMConfig refused osc.pushing_hz_v as 'would have no effect' while
    the kernel applied it: the field could be set only past validation (as
    tests/test_conventions.py did), never from a form or a config file, so
    simulate(supply_ripple=...) on the ILCM was dead for every real user.
    Through the validated path now, and it acts."""
    pll = make_pll("ilcm_250m_12g", {"osc.pushing_hz_v": "50e6"})
    hit = pll.simulate(40_000, seed=1, supply_ripple=(5e-3, 1e6))
    flat = make_pll("ilcm_250m_12g", {"osc.pushing_hz_v": "50e6"}).simulate(40_000, seed=1)
    assert not np.allclose(hit.freq_out, flat.freq_out)
    # the knobs it really cannot honour stay refused
    for field, value in (("osc.nl1", "0.1"), ("osc.v_min", "0.01")):
        with pytest.raises(ValueError, match="ILCM does not evaluate a tuning law"):
            make_pll("ilcm_250m_12g", {field: value})


@pytest.mark.parametrize("preset", ["sspll_19p2m_4p8g", "adpll_100m_10p05g"])
def test_mod_dp_gain_needs_mod_freq(preset):
    with pytest.raises(TypeError, match="mod_dp_gain scales the direct point"):
        make_pll(preset).simulate(2000, seed=1, mod_dp_gain=0.9)
    make_pll(preset).simulate(2000, seed=1, mod_dp_gain=1.0)          # the default
    mod = np.full(4000, 1e5)
    a = make_pll(preset).simulate(4000, seed=1, mod_freq=mod)
    b = make_pll(preset).simulate(4000, seed=1, mod_freq=mod, mod_dp_gain=0.9)
    assert not np.array_equal(a.phase_err_out, b.phase_err_out)


# ----------------------------------------------------------------- MDLLNL
@pytest.mark.parametrize("field", ["osc.nl1", "osc.nl2"])
def test_the_mdll_refuses_a_per_volt_nonlinearity(field):
    """As the ADPLL and ILCM do.  Accepted, nl1 = 0.5 took simulate() from
    281 fs to 21 ns on a tuning word in LSB."""
    with pytest.raises(ValueError, match="MDLL does not model DCO nonlinearity"):
        make_pll("mdll_150m_2p4g", {field: "0.1"})


# ------------------------------------------------------------------- RAIL
def test_analyze_says_when_the_adpll_word_cannot_reach_fout():
    """adpll_100m_10p05g needs word 2515.  With the word limited below that,
    simulate() never locks; analyze() used to read 118 fs and say nothing."""
    pll = make_pll("adpll_100m_10p05g", {"osc.v_max": "2489.85"})
    notes = [n for n in pll.analyze().notes if "tuning word" in n]
    assert len(notes) == 1 and "+2515 LSB" in notes[0] and "v_max=2489.85" in notes[0]
    assert any("never reached" in n for n in pll.simulate(40_000, seed=1).notes)
    low = make_pll("adpll_bb_100m_10p05g", {"osc.v_min": "2540"})
    assert any("v_min=2540" in n for n in low.analyze().notes)


def test_analyze_says_when_the_mdll_word_is_railed():
    pll = make_pll("mdll_150m_2p4g", {"osc.v_max": "-0.01"})
    assert any("tuning word" in n and "v_max=-0.01" in n for n in pll.analyze().notes)
    # a free-running error moves the word the loop needs: 2 MHz at 100 kHz/LSB
    ok = make_pll("mdll_150m_2p4g", {"osc.v_min": "-10", "osc.v_max": "10"})
    assert not any("tuning word" in n for n in ok.analyze().notes)
    assert any("tuning word -20 LSB" in n for n in ok.analyze(f_free_error=2e6).notes)


def test_no_stock_preset_gains_a_range_or_lock_note():
    """The new notes fire only where a limit is set or an error is given."""
    for name in sorted(presets.ALL_PRESETS):
        notes = presets.ALL_PRESETS[name]().analyze().notes
        assert not any("tuning word" in n or "realignment bound: the loop" in n
                       for n in notes), name


# ----------------------------------------------------------------- FREERR
def test_a_free_running_error_past_the_lock_range_is_flagged():
    """The ILCM prints a 75 MHz lock range; at 360 MHz its analytic spur is
    +3.2 dBc -- the ripple formula of a locked loop, far outside it.

    Since PR E that is the loop with nothing tracking the error (ftl off).
    With the FTL on the error is taken out and there is no spur to flag; the
    note then says the loop is out of lock until the FTL gets there
    (tests/test_dial_audit_corners.py)."""
    pll = make_pll("ilcm_250m_12g", {"ftl": "false"})
    far = pll.analyze(f_free_error=3.6e8)
    assert far.spurs_analytic["inj_spur_ref_offset"] == pytest.approx(3.17, abs=0.01)
    flagged = [n for n in far.notes if "realignment bound" in n and "cannot hold lock" in n]
    assert len(flagged) == 1 and "+360 MHz" in flagged[0] and "75 MHz" in flagged[0]
    for inside in (0.0, 2e6, 74e6, -74e6):
        assert not any("cannot hold lock" in n for n in pll.analyze(f_free_error=inside).notes)
    assert any("cannot hold lock" in n for n in pll.analyze(f_free_error=-76e6).notes)
    tracked = make_pll("ilcm_250m_12g").analyze(f_free_error=3.6e8)
    assert tracked.spurs_analytic == {}
    assert not any("cannot hold lock" in n for n in tracked.notes)
    assert any("out of lock until then" in n and "4.8x" in n for n in tracked.notes)


def test_the_mdll_bound_is_half_the_reference():
    pll = make_pll("mdll_150m_2p4g", {"tune_ki_lsb": "0"})    # fref 150 MHz, word frozen
    assert not any("cannot hold lock" in n for n in pll.analyze(f_free_error=74e6).notes)
    far = pll.analyze(f_free_error=76e6)
    assert any("cannot hold lock" in n and "75 MHz" in n for n in far.notes)
    tuned = make_pll("mdll_150m_2p4g").analyze(f_free_error=76e6)
    assert any("taken out by the tuning word (-760 LSB)" in n and "out of lock until then" in n
               for n in tuned.notes)
