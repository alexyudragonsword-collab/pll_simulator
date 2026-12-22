"""Channel-hop settling and the FLL hand-off stability bound."""
import numpy as np

from pllsim import presets
from pllsim.settling import fll_stability, hop_settling


def test_cppll_hop_settles_freq_then_phase():
    pll = presets.cppll_19p2m_4p8g()
    r = hop_settling(pll, pll.cfg.fout - 100e6, n_cycles=100_000, seed=1)
    assert np.isfinite(r.t_phase_s)
    assert r.t_phase_s < 500e-6              # ~90 us typical
    assert r.t_freq_s <= r.t_phase_s * 1.5   # freq pull-in leads phase


def test_adpll_hop_order_of_magnitude_faster():
    ad = hop_settling(presets.adpll_100m_10p05g(), 10.0503e9 - 100e6,
                      n_cycles=60_000, seed=1)
    assert ad.t_phase_s < 30e-6              # digital loop: ~9 us


def test_fll_segment_scales_with_hop():
    pll = presets.spll_frac_52m_6p253g()
    r1 = hop_settling(pll, pll.cfg.fout - 20e6, n_cycles=120_000, seed=1)
    pll2 = presets.spll_frac_52m_6p253g()
    r2 = hop_settling(pll2, pll2.cfg.fout - 100e6, n_cycles=120_000, seed=1)
    assert np.isfinite(r1.t_phase_s) and np.isfinite(r2.t_phase_s)
    # charge-budget slew: ~5x the hop needs ~3-7x the FLL time
    ratio = r2.fll_engaged_s / r1.fll_engaged_s
    # measured 5.10 for a 5x hop (seed 1, 120k): the FLL slews on a fixed
    # charge budget, so the time is linear in the hop.  3-7x brackets that
    # line without asserting the exact 5.0 a proportional taper never gives
    assert 3.0 < ratio < 7.0


def test_fll_stability_bound():
    # all FLL-assisted presets carry margin > 1 (hand-off guaranteed)
    for nm in ("sspll_19p2m_4p8g", "sspll_frac_19p2m_4p806g",
               "spll_100m_8g", "spll_frac_52m_6p253g"):
        st = fll_stability(presets.ALL_PRESETS[nm]())
        # measured 2026-12-22: 1.111 (both SSPLLs), 1.250 and 1.111 (SPLLs),
        # all four limited by the step through R2 (Kvco*i*R2 < f_release),
        # not by the slew: against the slew alone they read 2.27, 3.87 and
        # 2.55.  Until the engines integrated the control voltage that step
        # was mostly invisible, the presets carried 1.2-1.6x the current this
        # bound allows, and the check -- slew only -- passed them at 1.36+
        assert st["margin"] > 1.05, f"{nm}: margin {st['margin']:.2f}"
        assert st["i_fll_max_a"] == st["i_fll_max_step_a"] < st["i_fll_max_slew_a"]
    # 4x the current violates the bound -> the documented limit cycle
    pll = presets.spll_frac_52m_6p253g()
    pll.cfg.fll_i *= 4.0
    assert fll_stability(pll)["margin"] < 1.0    # 0.477 at 4x the current


def test_fll_step_bound_is_where_the_hand_off_ends():
    """The bound in the time domain.  sspll_19p2m_4p8g from 25 MHz off: at
    the preset's 0.3 uA (a 360 kHz step in a 400 kHz band) the FLL releases
    and stays released; at 1 uA (1.2 MHz, three times the band) it is still
    banging when the run ends.  0.6 uA is the case the old check could not
    see: inside the slew bound (0.68 uA), outside the step bound (0.33 uA).
    Measured over four seed / offset pairs: hand-off in 4 of 4 up to 1.8x
    the band, 1 of 4 at 2.2x, 0 of 4 at 3x."""
    def at(i_fll):
        pll = presets.sspll_19p2m_4p8g()
        pll.cfg.fll_i = i_fll
        return pll

    def tail(pll):
        sim = pll.simulate(60_000, seed=1, f_start_offset=-25e6)
        return (float(sim.cal_traces["fll_engaged"][-5000:].mean()),
                abs(float(sim.freq_out[-5000:].mean()) - pll.cfg.fout))

    assert fll_stability(at(0.3e-6))["margin"] > 1.0
    engaged, off = tail(at(0.3e-6))
    assert engaged == 0.0 and off < 5e3
    assert fll_stability(at(1.0e-6))["margin"] < 0.4
    engaged, _off = tail(at(1.0e-6))
    assert engaged > 0.5
    st = fll_stability(at(0.6e-6))
    assert st["i_fll_max_slew_a"] > 0.6e-6 > st["i_fll_max_step_a"]


def test_selector_candidates_clear_the_fll_bound():
    """The selector's sampling candidates took a fixed 1 or 2 uA; on a 12 k
    filter resistor that is 1.25x the release band (measured on the 52 MHz
    -> 6.24 GHz requirement).  They are capped at 0.8 of the bound now."""
    from pllsim.selector import Requirement, select
    seen = 0
    for req in (Requirement(fref=100e6, fout=10e9, jitter_fs_max=100.0),
                Requirement(fref=19.2e6, fout=4.8e9, jitter_fs_max=300.0),
                Requirement(fref=52e6, fout=6.24e9, jitter_fs_max=200.0),
                Requirement(fref=40e6, fout=2.4e9, jitter_fs_max=300.0)):
        for cand in select(req).candidates:
            pll = getattr(cand, "pll", None)
            if pll is None or not hasattr(pll.cfg, "fll_i"):
                continue
            seen += 1
            st = fll_stability(pll)
            assert st["i_fll_max_step_a"] >= 1.2 * pll.cfg.fll_i, (req, cand.arch, st)
    assert seen >= 6


def test_hop_works_on_free_running_architectures():
    """ILCM/MDLL take the start error as f_free_error, not f_start_offset."""
    for nm in ("ilcm_250m_12g", "mdll_150m_2p4g"):
        pll = presets.ALL_PRESETS[nm]()
        r = hop_settling(pll, pll.cfg.fout + 10e6, n_cycles=30_000, seed=1)
        assert r.f_from == pll.cfg.fout + 10e6
        assert 0.0 < r.t_freq_s < 1e-3          # the FTL pulls it in
