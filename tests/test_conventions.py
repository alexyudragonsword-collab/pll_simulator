"""The conventions analyze() and simulate() must agree on.

Each test here isolates ONE noise source or spur mechanism by making it
dominant, so a factor-of-2 in that single contributor cannot hide inside a
budget where something else dominates.  The architecture-level cross-domain
tests (test_cppll.py etc.) compare totals with 2.5-3 dB tolerances, which is
exactly wide enough to miss a 3 dB error in one term -- that is how the
sampler gm path stayed 3 dB low.
"""
from dataclasses import replace

import numpy as np
import pytest

from pllsim import presets
from pllsim.core.jitter import integrate_pn


def _dominance_and_ratio(make, source, boost_field, boost, n_cycles):
    # n_cycles is deliberately not defaulted: 400k cycles is the single
    # largest per-call cost in the suite, and it was invisible at the call
    # sites while it hid in a default
    """(share of that source in analyze, sim/analyze jitter ratio)."""
    p = make()
    setattr_path(p.cfg, boost_field, boost)
    ar = p.analyze()
    tot = integrate_pn(ar.f, ar.pn_breakdown["total"], *ar.int_band)
    share = integrate_pn(ar.f, ar.pn_breakdown[source], *ar.int_band) / tot
    q = make()
    setattr_path(q.cfg, boost_field, boost)
    sim = q.simulate(n_cycles, seed=5)
    return share, sim.jitter_fs / ar.jitter_fs


def setattr_path(cfg, dotted: str, value):
    obj = cfg
    parts = dotted.split(".")
    for p in parts[:-1]:
        obj = getattr(obj, p)
    # the block configs are frozen-ish dataclasses used by value; rebuild
    parent = cfg
    for p in parts[:-2]:
        parent = getattr(parent, p)
    if len(parts) == 1:
        setattr(cfg, parts[0], value)
    else:
        setattr(parent, parts[-2], replace(obj, **{parts[-1]: value}))


@pytest.mark.parametrize("preset,source", [
    ("sspll_19p2m_4p8g", "gm"),
    ("spll_100m_8g", "gm"),
])
def test_sampler_gm_noise_agrees_across_domains(preset, source):
    """The gm stage injects a charge once per cycle, not a duty-cycled current.

    A sampled sequence carries the 2x alias factor into the one-sided PSD
    (same as SampledKTC); a duty-scaled continuous source does not.  Getting
    that wrong put analyze() 3 dB under the time domain.
    """
    share, ratio = _dominance_and_ratio(
        presets.ALL_PRESETS[preset], source, "sampler.gm_noise_a2hz", 1e-19, n_cycles=400_000)
    # measured 2026-09-10 (seed 5, 400k): share 0.970 / 0.994, ratio 0.999 /
    # 0.960 (-0.01 / -0.36 dB); +/-1.4 dB is the 400k-cycle Welch spread with
    # margin, and 3 dB (the bug this catches) is twice outside it
    assert share > 0.9, f"gm only {100 * share:.0f}% of the budget; test is blind"
    assert 0.85 < ratio < 1.15, f"gm noise off by {20 * np.log10(ratio):.1f} dB"


@pytest.mark.parametrize("fc", [0.0, 100e3, 1e6])
def test_charge_pump_noise_agrees_across_domains(fc):
    """The reference the sampler path is compared against — flicker included.

    noise_source() has always carried a 1/f corner into analyze(); the time
    domain injected white charge only, so a default-corner run read ~2 dB low.
    """
    def make():
        p = presets.cppll_19p2m_4p8g()
        p.cfg.cp = replace(p.cfg.cp, flicker_corner=fc)
        return p
    share, ratio = _dominance_and_ratio(make, "cp", "cp.noise_a2hz", 1e-19, n_cycles=400_000)
    # measured 2026-09-10 (seed 5, 400k): share 0.965 / 0.975 / 0.993 for
    # fc = 0 / 100k / 1M, ratio 0.923 / 0.933 / 0.967 (-0.69 / -0.60 / -0.29
    # dB) -- the white-only time domain read ~2 dB low before the corner was
    # primed, which the 0.85 floor (-1.4 dB) still catches
    assert share > 0.9
    assert 0.85 < ratio < 1.15, f"CP off by {20 * np.log10(ratio):.1f} dB"


def test_leakage_reference_spur_is_the_single_impulse_sideband():
    """Leakage: L_spur = 20log10(beta/2), beta = Kvco*V1/fref, V1 = 2*dq*fref*|Z|.

    A constant leakage current has NO component at fref -- it is DC.  The
    fundamental comes entirely from the narrow CP pulse the loop uses to cancel
    it, one impulse of area dq = I_leak/fref per period, whose fundamental has
    peak amplitude 2*dq*fref.  So for leakage the single-impulse formula is
    exactly right, and this pins it.
    """
    p = presets.cppll_19p2m_4p8g()
    c = p.cfg
    c.cp = replace(c.cp, mismatch_pct=0.0, leakage_a=2e-9)
    got = p.analyze().spurs_analytic["ref_spur"]

    dq = abs(c.cp.leakage_a / c.fref)
    from pllsim.blocks.loopfilter import LoopFilter
    z = abs(LoopFilter(c.filt, 1.0 / c.fref).transimpedance(np.array([c.fref]))[0])
    beta = c.osc.gain * (2.0 * dq * c.fref * z) / c.fref
    expect = 20.0 * np.log10(beta / 2.0)
    # measured 2026-09-10: -101.091 vs -101.091 dBc, identical to 3 decimals;
    # the 1 dB is for the single-impulse form of a narrow pulse, not for slack
    assert abs(got - expect) < 1.0, f"{got:.1f} dBc vs textbook {expect:.1f} dBc"


def test_mismatch_reference_spur_is_doublet_suppressed():
    """Mismatch is NOT a single impulse, and treating it as one overstates it.

    In lock a type-II loop has already driven the net per-period charge to
    zero, so what is left is a pair of opposite-sign pulses inside the reset
    window.  They cancel in area, and the fref component survives only through
    their separation: a factor 2*sin(pi*fref*dt_sep) below the single-impulse
    answer, which for a 200 ps reset at 19.2 MHz is ~38 dB.
    """
    p = presets.cppll_19p2m_4p8g()
    c = p.cfg
    c.cp = replace(c.cp, mismatch_pct=3.0, leakage_a=0.0)
    got = p.analyze().spurs_analytic["ref_spur"]

    dq = abs(c.cp.icp * 0.01 * c.cp.mismatch_pct * c.cp.t_reset)
    from pllsim.blocks.loopfilter import LoopFilter
    z = abs(LoopFilter(c.filt, 1.0 / c.fref).transimpedance(np.array([c.fref]))[0])
    naive = 20.0 * np.log10(c.osc.gain * (2.0 * dq * c.fref * z) / c.fref / 2.0)
    suppression = 20.0 * np.log10(2.0 * np.sin(np.pi * c.fref * c.cp.t_reset / 2.0))
    # measured 2026-09-10: -100.47 vs naive+suppression -100.73 (+0.26 dB;
    # the exact Fourier coefficient against the small-angle doublet form),
    # and 38.1 dB under the naive answer
    assert abs(got - (naive + suppression)) < 1.5
    assert got < naive - 30.0, "the doublet suppression is the whole point"


@pytest.mark.fine_heavy
@pytest.mark.parametrize("mismatch,leakage", [(0.0, 2e-9), (3.0, 0.0), (2.0, 1e-9)])
def test_reference_spur_matches_the_time_domain(mismatch, leakage):
    """The claim that used to be untestable, now tested.

    This convention was pinned analytically with a note saying the time domain
    could not check it, because a record sampled once per reference edge puts
    the fref tone at its own sampling rate.  With an oversampled record it can,
    and it does -- provided the sampling resolves the reset pulse, which is why
    M is set from t_reset rather than picked.
    """
    p = presets.cppll_19p2m_4p8g()
    c = p.cfg
    c.cp = replace(c.cp, mismatch_pct=mismatch, leakage_a=leakage)
    want = p.analyze().spurs_analytic["ref_spur"]
    m = int(np.ceil(1.0 / (c.fref * c.cp.t_reset)))
    got = p.simulate(4000, noise=False, fine_oversample=m).spurs_fft[c.fref]
    # measured 2026-09-10: +0.00 / -0.10 / -0.06 dB for the three cases
    assert abs(got - want) < 1.0, f"time domain {got:.1f} vs analytic {want:.1f}"


@pytest.mark.parametrize("preset", ["cppll_frac_38p4m_6g", "adpll_bb_100m_10p05g",
                                    "sspll_frac_19p2m_4p806g",
                                    "spll_frac_52m_6p253g"])
def test_dtc_jitter_reaches_the_linear_budget(preset):
    """DTC random jitter is injected in the time domain by every frac engine,
    so it has to appear in every frac analyze() too."""
    lo = presets.ALL_PRESETS[preset]()
    lo.cfg.frac.dtc = replace(lo.cfg.frac.dtc, jitter_rms_s=0.0)
    hi = presets.ALL_PRESETS[preset]()
    hi.cfg.frac.dtc = replace(hi.cfg.frac.dtc, jitter_rms_s=1e-12)
    j_lo, j_hi = lo.analyze().jitter_fs, hi.analyze().jitter_fs
    # measured 2026-09-10: 1 ps of DTC jitter multiplies the budget by 2.32 /
    # 2.27 / 1.72 / 1.17 (CPPLL / ADPLL-bb / SSPLL / SPLL); 1 % is the
    # "moved at all" floor, and the one that was blind moved by exactly 1.00
    assert j_hi > 1.01 * j_lo, (
        f"{preset}: 1 ps of DTC jitter moved analyze() from {j_lo:.1f} to "
        f"{j_hi:.1f} fs — the budget is blind to it")
    assert "dtc_jitter" in hi.analyze().pn_breakdown


def test_bbpd_sigma_includes_dtc_jitter():
    """The BBPD's linearized gain is set by the jitter at its input, so DTC
    jitter must move the predicted loop bandwidth, not just the noise."""
    lo = presets.adpll_bb_100m_10p05g()
    lo.cfg.frac.dtc = replace(lo.cfg.frac.dtc, jitter_rms_s=0.0)
    hi = presets.adpll_bb_100m_10p05g()
    hi.cfg.frac.dtc = replace(hi.cfg.frac.dtc, jitter_rms_s=500e-15)
    # measured 2026-09-10: 500 fs of DTC jitter on a 100 fs BBPD puts the UGB
    # at 0.403 of the clean one; 0.97 asks only that it moved
    assert hi.analyze().loop.f_ugb < 0.97 * lo.analyze().loop.f_ugb


# --------------------------------------------------- kwargs that did nothing
def test_adpll_rejects_kwargs_its_mode_cannot_honour():
    """A silently dropped mod_freq returns a normal-looking SimResult with no
    modulation in it, and the EVM then reads as noise-limited."""
    mod = np.zeros(5_000)
    mod[1000:] = 1e6
    bb = presets.adpll_bb_100m_10p05g()
    with pytest.raises(TypeError, match="mod_freq"):
        bb.simulate(5_000, mod_freq=mod)
    with pytest.raises(TypeError, match="tdc_cal"):
        presets.adpll_bb_100m_10p05g().simulate(5_000, tdc_cal=object())
    with pytest.raises(TypeError, match="dtc_gain_init_error"):
        presets.adpll_100m_10p05g().simulate(5_000, dtc_gain_init_error=0.05)
    # the supported combinations still run
    presets.adpll_100m_10p05g().simulate(3_000, mod_freq=np.zeros(3_000))
    presets.adpll_bb_100m_10p05g().simulate(3_000, dtc_gain_init_error=0.02)


def test_fll_stability_says_which_architectures_have_an_fll():
    from pllsim.settling import fll_stability
    assert fll_stability(presets.sspll_19p2m_4p8g())["margin"] > 0   # 1.36 measured
    for nm in ("cppll_19p2m_4p8g", "adpll_100m_10p05g", "ilcm_250m_12g",
               "mdll_150m_2p4g"):
        with pytest.raises(TypeError, match="no FLL hand-off"):
            fll_stability(presets.ALL_PRESETS[nm]())


def test_unconverged_calibration_is_flagged_not_silently_reported():
    """bench_dartizio23 gear-shifts its DTC LMS at 100k cycles; below that the
    jitter is dominated by an uncalibrated fractional spur."""
    short = presets.bench_dartizio23_adpllbb_500m_9p2515g().simulate(80_000, seed=1)
    assert short.jitter_fs > 1000            # 24 ps measured, not the 78 fs headline
    assert any("still settling" in n for n in short.notes), short.notes
    long = presets.bench_dartizio23_adpllbb_500m_9p2515g().simulate(250_000, seed=1)
    assert long.jitter_fs < 150                # 79.1 fs measured 2026-09-10 (seed 1)
    assert not any("still settling" in n for n in long.notes)


# ------------------------------------------- knobs that only some engines read
@pytest.mark.parametrize("preset", ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g",
                                    "spll_100m_8g", "adpll_100m_10p05g",
                                    "mdll_150m_2p4g"])
def test_tuning_nonlinearity_reaches_every_engine_that_has_a_tuning_law(preset):
    """nl1/nl2 live on the shared OscConfig, so an engine that computes
    f0 + gain*ctrl by hand accepts them and ignores them."""
    # a locked loop lands on fout whatever the tuning law is, so the tell is
    # the settled CONTROL value: it has to move to compensate the compression
    p = presets.ALL_PRESETS[preset]()
    base = p.simulate(20_000, seed=1).ctrl[-2000:].mean()
    q = presets.ALL_PRESETS[preset]()
    v = q.cfg.osc.v_for(q.cfg.fout)
    q.cfg.osc = replace(q.cfg.osc, nl1=-0.2 / max(abs(v), 1e-9))
    moved = q.simulate(20_000, seed=1).ctrl[-2000:].mean()
    # measured 2026-09-10: the control moves by 38 % on the four voltage /
    # word loops (0.833 -> 1.152 V, 2515 -> 3476 LSB) and the MDLL's tuning
    # word by 800x; 1 % is the "moved at all" floor
    assert abs(moved - base) > 0.01 * max(abs(base), 1e-9), (
        f"{preset} ignores Kvco nonlinearity: control settled at {base:.6g} "
        f"either way")


def test_ilcm_rejects_tuning_knobs_it_cannot_honour():
    """The ILCM's FTL corrects frequency directly in Hz — there is no v->f law
    for nl1/nl2/v_max to act on, so accepting them would be a silent no-op."""
    from pllsim.arch.ilcm import ILCMConfig
    c = presets.ilcm_250m_12g().cfg
    with pytest.raises(ValueError, match="does not evaluate a tuning law"):
        ILCMConfig(fref=c.fref, fout=c.fout, osc=replace(c.osc, nl1=-0.05))
    with pytest.raises(ValueError, match="does not evaluate a tuning law"):
        ILCMConfig(fref=c.fref, fout=c.fout, osc=replace(c.osc, v_max=1.0))


def test_realignment_architectures_report_the_same_jitter_quantity():
    """ILCM and MDLL both reset accumulated phase once per reference period,
    so both must integrate the oversampled phase or neither does."""
    il = presets.ilcm_250m_12g().simulate(40_000, seed=1)
    md = presets.mdll_150m_2p4g().simulate(40_000, seed=1)
    for sim in (il, md):
        assert sim.spurs_fft, "no spur table: fine_oversample disabled"
        assert any("intra-period" in n for n in sim.notes), sim.notes
    coarse = presets.ilcm_250m_12g().simulate(40_000, seed=1, fine_oversample=0)
    assert any("NOT included" in n for n in coarse.notes)


def test_no_spur_reported_when_there_is_nothing_to_report():
    """-600 dBc from log10(1e-30) reads as 'spurless by design'."""
    for nm in ("ilcm_250m_12g", "mdll_150m_2p4g"):
        assert presets.ALL_PRESETS[nm]().analyze().spurs_analytic == {}
    # an error the FTL takes out is nothing to report either (it was: the
    # argument used to be a residual whatever the FTL did)
    assert presets.ilcm_250m_12g().analyze(f_free_error=2e6).spurs_analytic == {}
    frozen = presets.ilcm_250m_12g()
    frozen.cfg.ftl = False
    ar = frozen.analyze(f_free_error=2e6)
    # -41.9 dBc measured 2026-09-10; the window says "a real sideband", not
    # a -600 dBc placeholder and not a positive number
    assert -60 < ar.spurs_analytic["inj_spur_ref_offset"] < 0


def test_adpll_tdc_tabulates_its_fractional_spur():
    """TDC mode takes a fractional FCW natively, so the beat is really there."""
    p = presets.adpll_100m_10p05g()
    assert p.cfg.fcw % 1.0 > 0
    assert any("fractional FCW" in n for n in p.analyze().notes)
    spurs = [v for v in p.simulate(200_000, seed=1).spurs_fft.values()
             if np.isfinite(v)]
    assert spurs and max(spurs) > -90      # ~-72 dBc at 0.6 MHz


def test_selector_will_not_recommend_an_engine_that_cannot_modulate():
    from pllsim.modulation import supports_two_point, two_point_presets
    from pllsim.selector import Requirement, select
    rep = select(Requirement(fref=40e6, fout=5.0125e9, jitter_fs_max=2000,
                             modulation=True))
    for c in rep.candidates:
        if c.feasible:
            assert supports_two_point(c.pll)
    assert rep.best is not None and supports_two_point(rep.best.pll)
    # and the GUIs read the same predicate rather than their own name list
    assert "adpll_bb_100m_10p05g" not in two_point_presets()
    assert "adpll_100m_10p05g" in two_point_presets()


# ------------------------------- shared knobs: implemented, or refused loudly
@pytest.mark.parametrize("preset", ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g",
                                    "spll_100m_8g", "adpll_100m_10p05g",
                                    "adpll_bb_100m_10p05g", "ilcm_250m_12g",
                                    "mdll_150m_2p4g"])
def test_supply_pushing_reaches_every_engine(preset):
    """pushing_hz_v is on the shared OscConfig; for a long time only the CPPLL
    read it, so it was a decoration on the other five."""
    p = presets.ALL_PRESETS[preset]()
    p.cfg.osc = replace(p.cfg.osc, pushing_hz_v=50e6)
    f_r = min(1e6, p.cfg.fref / 8)
    hit = p.simulate(40_000, seed=1, supply_ripple=(5e-3, f_r))
    flat = presets.ALL_PRESETS[preset]().simulate(40_000, seed=1)
    assert not np.allclose(hit.freq_out, flat.freq_out)


@pytest.mark.parametrize("preset", ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g",
                                    "spll_100m_8g"])
def test_band_search_runs_in_every_architecture_that_accepts_bands(preset):
    p = presets.ALL_PRESETS[preset]()
    p.cfg.osc = replace(p.cfg.osc, n_bands=32, band_step_hz=40e6)
    sim = p.simulate(40_000, seed=1)
    assert sim.cal_traces.get("band_select") is not None
    # measured 2026-09-10 (seed 1, 40k): |ferr|/fout = 5.7e-7 / 2.3e-7 /
    # 1.0e-6 (CPPLL / SSPLL / SPLL) -- the loop's noise floor, 100x under
    assert abs(sim.freq_out[-1] - p.cfg.fout) < 1e-4 * p.cfg.fout


@pytest.mark.parametrize("preset", ["adpll_100m_10p05g", "ilcm_250m_12g",
                                    "mdll_150m_2p4g"])
def test_architectures_without_a_band_search_refuse_bands(preset):
    """export emits a band-search FSM for any osc.n_bands > 1, so an engine
    that never searches must not accept the field."""
    cfg = presets.ALL_PRESETS[preset]().cfg
    fields = dict(cfg.__dict__)
    fields["osc"] = replace(cfg.osc, n_bands=8, band_step_hz=1e6)
    with pytest.raises(ValueError, match="coarse-band search"):
        type(cfg)(**fields)


@pytest.mark.parametrize("preset", ["sspll_frac_19p2m_4p806g",
                                    "spll_frac_52m_6p253g",
                                    "adpll_bb_100m_10p05g"])
def test_lut_cal_is_refused_where_it_is_not_wired(preset):
    """It lives on the shared FracConfig but only the CPPLL consumes it.
    Wiring it naively into the others measurably made the INL spur worse with
    either update sign, so refusing beats silently ignoring."""
    from pllsim.calibration.lms import LUTCal
    cfg = presets.ALL_PRESETS[preset]().cfg
    cfg.frac.dtc_lut_cal = LUTCal(k=8, lo=-1.0, hi=0.0, mu=1e-15)
    with pytest.raises(ValueError, match="dtc_lut_cal"):
        type(cfg)(**cfg.__dict__)


def test_spur_spectrum_plot_is_reachable():
    """plot_spur_spectrum had no caller anywhere -- not an example, not a GUI,
    not a test -- so nothing would have noticed it breaking."""
    import matplotlib
    matplotlib.use("Agg")
    from pllsim.plotting import plot_spur_spectrum
    pll = presets.cppll_frac_38p4m_6g()
    sim = pll.simulate(40_000, seed=2)
    fig = plot_spur_spectrum(sim, ar=presets.cppll_frac_38p4m_6g().analyze())
    assert fig is not None
    import matplotlib.pyplot as plt
    plt.close(fig)
