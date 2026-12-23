"""One DTC gain error for both domains (dial audit, the owner's decision
"unify" for ``frac.dtc.gain_error_residual``).

analyze() used to assume the residual whatever the calibration did, while
simulate() ran an exact DTC with the gain LMS on -- two different circuits.
On sspll_frac_19p2m_4p806g the model read 287.9 fs against 137.4 fs, 242 fs
of it from a 1 % residual the run never had.

The rule now, read from the configuration alone (arch.base.dtc_gain_error):
the field is the DTC's gain error when nothing corrects it.  A gain LMS that
adapts removes it in both domains; without one both keep it.
"""
import numpy as np
import pytest

from pllsim.arch.base import dtc_gain_error, dtc_start_gain_error, gain_lms_adapts
from pllsim.guiutil import frac_presets, make_pll, simulate_kwargs, spur_page_pll

DTC = ["cppll_frac_38p4m_6g", "sspll_frac_19p2m_4p806g", "spll_frac_52m_6p253g",
       "adpll_bb_100m_10p05g"]
LMS_OFF = {"frac.dtc_cal.mu": "0", "frac.dtc_cal.mu_final": "0"}


def _frac_spurs(res):
    d = res.spurs_analytic if hasattr(res, "spurs_analytic") else res.spurs_fft
    out = {}
    for k, v in d.items():
        if isinstance(k, str):
            if not k.startswith("frac_spur@"):
                continue
            k = float(k.split("@")[1][:-2])
        if np.isfinite(v):
            out[round(float(k))] = float(v)
    return out


# ------------------------------------------------------------------ the rule
def test_every_dtc_preset_is_covered():
    """The four reference presets above and three benchmarks: all carry a
    gain LMS, which is why none of their time-domain numbers move."""
    names = frac_presets()
    assert set(DTC) <= set(names) and len(names) == 7
    for n in names:
        assert gain_lms_adapts(make_pll(n).cfg.frac)


@pytest.mark.parametrize("name", DTC)
def test_lms_adapting_means_removed_in_both_domains(name):
    p = make_pll(name)
    assert dtc_gain_error(p.cfg.frac)[0] == 0.0
    assert dtc_start_gain_error(p.cfg.frac, None) == (0.0, [])
    # the field is inert here: a change moves nothing, the note included
    q = make_pll(name, {"frac.dtc.gain_error_residual": "0.05"})
    a, b = p.analyze(), q.analyze()
    assert a.jitter_fs == b.jitter_fs and a.notes == b.notes
    assert a.spurs_analytic == b.spurs_analytic
    assert [n for n in a.notes if "removed by the gain LMS" in n]
    assert not [k for k in a.pn_breakdown if k in ("dsm_residual", "dsm_quant")]
    s, t = p.simulate(6_000, seed=1), q.simulate(6_000, seed=1)
    assert np.array_equal(s.phase_err_out, t.phase_err_out)


@pytest.mark.parametrize("name", DTC)
def test_no_lms_means_kept_in_both_domains(name):
    p = make_pll(name, LMS_OFF)
    eps = p.cfg.frac.dtc.gain_error_residual
    assert not gain_lms_adapts(p.cfg.frac)
    assert dtc_gain_error(p.cfg.frac)[0] == eps == 0.01
    a = p.analyze()
    assert [n for n in a.notes if "uncorrected" in n]
    assert [k for k in a.pn_breakdown if k in ("dsm_residual", "dsm_quant")]
    s = p.simulate(6_000, seed=1)
    assert [n for n in s.notes if "uncorrected" in n]
    # the run is the one an explicit error of the same size gives
    t = p.simulate(6_000, seed=1, dtc_gain_init_error=eps)
    assert np.array_equal(s.phase_err_out, t.phase_err_out)
    # and not the one with an exact DTC
    u = p.simulate(6_000, seed=1, dtc_gain_init_error=0.0)
    assert not np.array_equal(s.phase_err_out, u.phase_err_out)
    assert not [n for n in u.notes if "uncorrected" in n]


def test_mu_alone_is_not_off():
    """The presets gear-shift to mu_final: with mu = 0 the LMS still adapts
    after the shift, so the error is still removed."""
    p = make_pll(DTC[1], {"frac.dtc_cal.mu": "0"})
    assert gain_lms_adapts(p.cfg.frac)
    p.cfg.frac.dtc_cal = None
    assert not gain_lms_adapts(p.cfg.frac)


def test_start_error_precedence():
    p = make_pll(DTC[1], LMS_OFF)
    f = p.cfg.frac
    assert dtc_start_gain_error(f, None)[0] == 0.01
    assert dtc_start_gain_error(f, 0.0) == (0.0, [])
    assert dtc_start_gain_error(f, 0.05) == (0.05, [])
    assert dtc_start_gain_error(f, None, drift=np.zeros(4)) == (0.0, [])
    assert dtc_start_gain_error(None, None) == (0.0, [])
    f.dtc.gain_error_residual = 0.0
    assert dtc_start_gain_error(f, None) == (0.0, [])


# ------------------------------------------------- the two domains, measured
@pytest.mark.parametrize("name,pair", [
    ("sspll_frac_19p2m_4p806g", (23040, 4805760)),
    ("spll_frac_52m_6p253g", (62400, 13015600))])
def test_uncorrected_error_gives_the_same_lines(name, pair):
    """1 % with no LMS, 200k cycles: SSPLL -52.0 / -54.6 dBc, the two domains
    0.03 dB apart on both lines; SPLL -51.6 / -81.3 predicted, -51.0 / -80.1
    measured.  Before, the run had neither line (the LMS removed an error it
    was never given).

    The SPLL's second line sits at fref/4, where its continuous-time closed
    loop is 1.39 dB under the exact sampled one (LoopFilter.charge_mean_tf_z
    against Z(s)/s): the run is 1.20 dB over the model, 0.19 dB from the
    sampled loop.  The SSPLL's model is the sampled loop and has no such
    term.  (-58.5 and -81.6 were the readings while the engines held the
    control voltage; the SPLL's agreement at fref/4 then was the hold
    cancelling the model's error.)"""
    p = make_pll(name, LMS_OFF)
    pred, meas = _frac_spurs(p.analyze()), _frac_spurs(p.simulate(200_000, seed=1))
    sampled = name.startswith("sspll")
    assert meas[pair[0]] == pytest.approx(pred[pair[0]], abs=0.2 if sampled else 1.0)
    assert meas[pair[1]] - pred[pair[1]] == pytest.approx(
        0.0 if sampled else 1.2, abs=0.2 if sampled else 0.5)
    assert pred[pair[0]] == pytest.approx(-51.75, abs=0.3)
    stock = _frac_spurs(make_pll(name).simulate(200_000, seed=1))
    assert stock.get(pair[0], -200.0) < -70.0


@pytest.mark.parametrize("name,before,after", [
    ("sspll_frac_19p2m_4p806g", 345.73, 171.97),
    ("bench_markulic16_sspll_frac_40m_10p25g", 199.64, 166.91),
    ("cppll_frac_38p4m_6g", 187.20, 179.10),
    ("spll_frac_52m_6p253g", 258.41, 248.18),
    ("adpll_bb_100m_10p05g", 112.91, 107.72),
    ("bench_dartizio23_adpllbb_500m_9p2515g", 59.23, 58.57),
    ("bench_wu19_spll_frac_52m_6p253g", 81.48, 79.33)])
def test_stock_linear_model_no_longer_budgets_a_residual(name, before, after):
    """The seven headline figures that moved, pinned with what they were.
    (The five analog rows were re-pinned on 2026-12-22, when the filter
    resistors' linear paths became exact: 287.87/155.56, 198.96/165.92,
    188.20/180.15, 257.97/247.72 and 80.85/78.69 until then.  The four
    sampling-loop rows again the same day, when their loop gain took the mean
    of the control voltage over the period instead of its value at the end:
    287.89/155.60, 199.18/166.18, 258.33/248.10 and 81.40/79.25 until then --
    the stock SSPLL's crossover moved from 0.87 to 1.24 MHz with it.  The
    two ADPLL rows on 2026-12-23, when analyze() began to report the
    output's continuous-time phase (issue #94): 153.88/141.83 and
    59.33/58.60 until then, the first pair mostly a copy of the in-band
    plateau at fref.)"""
    p = make_pll(name)
    assert p.analyze().jitter_fs == pytest.approx(after, abs=0.01)
    q = make_pll(name)
    q.cfg.frac.dtc_cal = None
    assert q.analyze().jitter_fs == pytest.approx(before, abs=0.01)


@pytest.mark.sweep
@pytest.mark.parametrize("name,was,now", [
    ("sspll_frac_19p2m_4p806g", 6.84, 0.46),
    ("bench_markulic16_sspll_frac_40m_10p25g", 2.33, 0.46),
    ("cppll_frac_38p4m_6g", 3.00, 0.55)])
def test_cross_domain_gap_closed_where_the_residual_was_the_gap(name, was, now):
    """Worst comparison band, 120k cycles, seed 1.  The residual was being
    absorbed by the dsm-tonal allowance.  (1.29 / 0.72 / 1.61 when this was
    written; the rest went with the held control voltage, issue #96.)"""
    from pllsim.validation import compare_domains
    c = compare_domains(make_pll(name), n_cycles=120_000, seed=1)
    assert c.worst_db == pytest.approx(now, abs=0.4)
    assert c.worst_db < was - 1.0


# ------------------------------------------------------------- front ends
def test_workbench_zero_leaves_the_engines_start():
    """simulate_kwargs passed an explicit 0.0, which would now put the
    form's "no error" over the configuration's error on a loop with no LMS."""
    p = make_pll(DTC[1], LMS_OFF)
    kw = simulate_kwargs(p, seed=1)
    assert "dtc_gain_init_error" not in kw
    assert [n for n in p.simulate(4_000, **kw).notes if "uncorrected" in n]
    assert simulate_kwargs(p, seed=1, dtc_gain_init_error=0.02)[
        "dtc_gain_init_error"] == 0.02


@pytest.mark.parametrize("name", DTC)
def test_spur_page_recipe_is_one_circuit(name):
    """webgui, guiqt and the bridge build the page's loop here: the typed
    gain error survives into both the table and the measured spectrum."""
    p = spur_page_pll(name, 50e-15, 1.0, 0.002)
    assert p.cfg.frac.dtc_cal is None
    assert p.cfg.frac.dtc.inl_sin == (50e-15, 1.0, 0.3)
    assert dtc_gain_error(p.cfg.frac)[0] == 0.002
    a0 = spur_page_pll(name, 50e-15, 1.0, 0.0).analyze()
    assert _frac_spurs(p.analyze()) != _frac_spurs(a0)
    kw = simulate_kwargs(p, seed=2)
    s = p.simulate(4_000, **kw)
    assert [n for n in s.notes if "uncorrected" in n]
    assert spur_page_pll(name, 0.0, 1.0, 0.0).cfg.frac.dtc.inl_sin == ()
    q = spur_page_pll(name, 50e-15, 1.0, 0.002, frac=0.0161)
    assert q.cfg.frac.frac == 0.0161
    assert q.cfg.fout == (int(q.cfg.fout / q.cfg.fref) + 0.0161) * q.cfg.fref


def test_spur_page_recipe_refuses_an_integer_preset():
    with pytest.raises(TypeError, match="no DTC"):
        spur_page_pll("cppll_19p2m_4p8g", 50e-15, 1.0, 0.002)
