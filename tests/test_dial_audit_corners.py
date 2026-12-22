"""Dial audit, fix PR E: what the corner axes reach (TEMP, CORNERF0, VDD).

Three corner axes read correctly and did nothing where they should have
acted, or acted and said nothing:

TEMP      Corner.temp_c set a temperature only on blocks that had one.  The
          CPPLL had none, so SS_125C ran its pump and its filter resistors
          at 290 K.  On the sampling loops it reached the gm noise alone:
          the linear kT/C source and the filter resistor were built at the
          default, while the engine's kT/C draw followed the field -- on
          spll_100m_8g, where kT/C is 178 of 208 fs, the two domains parted
          by 6 dB at ten times the temperature.
CORNERF0  The ILCM and MDLL engines read osc.f0 as the free-running error;
          their analyze() read only its own f_free_error argument, and took
          that as a residual whatever the tracking loop did.
VDD       Kept, and the report now says what the supply did (the test for
          it is with the corner declarations, tests/test_field_dial.py).

Every number below was measured on the day (2026-12-21) before it was
written down; the time-domain ones are in ``cairn/cross-domain.md``.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from pllsim import presets
from pllsim.arch.ilcm import injection_spur_dbc
from pllsim.blocks.chargepump import CPConfig
from pllsim.core.jitter import rms_jitter_fs
from pllsim.corners import (
    STANDARD_CORNERS,
    TT,
    Corner,
    apply_corner,
    corner_report,
    corner_table,
)
from pllsim.guiutil import make_pll

HOT = Corner("hot", temp_c=125.0)
K_HOT = (125.0 + 273.15) / (27.0 + 273.15)        # 1.3265: +1.227 dB


def _part(pll, name: str) -> float:
    ar = pll.analyze()
    return rms_jitter_fs(ar.f, ar.pn_breakdown[name], pll.cfg.fout, *pll.cfg.int_band)


# ----------------------------------------------------------------------- TEMP
def test_the_corner_temperature_reaches_the_cppll():
    """It was the finding: Corner(temp_c=125) left the row at 258.304313 fs
    (257.1463 since the resistors' paths became exact)."""
    pll = make_pll("cppll_19p2m_4p8g")
    tt, hot = corner_report(pll, [TT, HOT])
    assert tt.jitter_fs == pytest.approx(257.1463, abs=1e-4)
    assert hot.jitter_fs == pytest.approx(261.6646, abs=1e-3)
    at = apply_corner(pll, HOT)
    assert at.cfg.cp.temp_k == pytest.approx(290.0 * K_HOT)
    # every thermal term by the temperature ratio, and nothing else at all
    for name in ("cp", "lf_r2", "lf_r3"):
        assert (_part(at, name) / _part(pll, name)) ** 2 == pytest.approx(K_HOT, rel=1e-9), name
    for name in ("ref", "vco", "divider"):
        assert _part(at, name) == _part(pll, name), name


def test_a_measured_pump_noise_is_used_as_given(monkeypatch):
    """noise_a2hz given outright is a figure taken at some temperature; the
    corner leaves it alone and still moves the resistors beside it."""
    pll = make_pll("cppll_19p2m_4p8g", {"cp.noise_a2hz": "1e-23"})
    at = apply_corner(pll, HOT)
    assert _part(at, "cp") == _part(pll, "cp")
    assert _part(at, "lf_r2") > _part(pll, "lf_r2")

    def records(ov):
        return [make_pll("cppll_19p2m_4p8g", {**ov, **t}).simulate(4000, seed=1).phase_err_out
                for t in ({}, {"cp.temp_k": "400"})]

    # in the run the field reaches two things, the pump's thermal charge and
    # the filter resistors.  With the pump's figure given, the resistors are
    # all that is left of it ...
    cold, hot = records({"cp.noise_a2hz": "1e-23"})
    assert not np.array_equal(cold, hot)
    # ... and with them silenced the record does not move at all
    from pllsim.blocks.loopfilter import LoopFilter
    monkeypatch.setattr(LoopFilter, "resistor_phase", lambda self, n, *a: np.zeros(n))
    cold, hot = records({"cp.noise_a2hz": "1e-23"})
    assert np.array_equal(cold, hot)
    # where a pump left to its default still follows the temperature
    cold, hot = records({})
    assert not np.array_equal(cold, hot)


def test_pump_temperature_is_validated_and_defaults_to_the_old_constant():
    with pytest.raises(ValueError, match="temp_k must be positive"):
        CPConfig(icp=1e-4, temp_k=0.0)
    # 290 K was a literal in default_noise(); as a field it must give the
    # same float, or every CPPLL figure moves in the last digit
    cp = CPConfig(icp=1e-4)
    assert cp.default_noise() == 4 * 1.380649e-23 * 290.0 * (2.0 / 3.0) * 2.0 * (1e-4 / 0.15)


@pytest.mark.parametrize("name", ["sspll_19p2m_4p8g", "spll_100m_8g"])
def test_every_thermal_term_of_a_sampling_loop_follows_its_temperature(name):
    """kT/C and the filter resistor were built at the default: only gm moved."""
    pll = make_pll(name)
    hot = make_pll(name, {"sampler.temp_k": "580"})          # twice the default
    for part in ("sampler_ktc", "gm", "lf_r2"):
        assert (_part(hot, part) / _part(pll, part)) ** 2 == pytest.approx(2.0, rel=1e-9), part
    assert _part(hot, "vco") == _part(pll, "vco")


def test_spll_domains_keep_their_ratio_as_temperature_rises():
    """The engine's kT/C draw always followed sampler.temp_k.  With the
    linear source fixed at 290 K the two domains read 207.6 / 196.2 fs at
    290 K and 246.2 / 370.3 fs at 1160 K; then 394.6 / 370.3.  With the
    oscillator integrating the control voltage: 208.0 / 209.0 fs and 395.5 /
    398.6 fs at 120k cycles."""
    ratio = []
    for t in ("290", "1160"):
        ov = {"sampler.temp_k": t}
        ratio.append(make_pll("spll_100m_8g", ov).analyze().jitter_fs
                     / make_pll("spll_100m_8g", ov).simulate(120_000, seed=1).jitter_fs)
    # 0.996 and 0.992 here (1.007 and 1.008 at 200k cycles); the old model
    # gave 0.665 at 1160 K.  Both read 1.06 while the engine held the control
    # voltage through each period -- that 6 % was the hold
    assert ratio[0] == pytest.approx(1.0, abs=0.025)
    assert ratio[1] == pytest.approx(ratio[0], abs=0.025)


def test_the_temperature_axis_is_a_deviation_from_nominal():
    """It assigned the corner's kelvin outright, so the blocks' 290 K default
    stepped to 300.16 K between 27 C and 27.01 C: 207.61 -> 210.75 fs on
    spll_100m_8g for a hundredth of a degree."""
    pll = make_pll("spll_100m_8g")
    tt, warm = corner_report(pll, [TT, Corner("w", temp_c=27.01)])
    assert tt.jitter_fs == pll.analyze().jitter_fs
    assert warm.jitter_fs == pytest.approx(tt.jitter_fs, rel=3e-5)
    assert warm.jitter_fs > tt.jitter_fs
    assert apply_corner(pll, HOT).cfg.sampler.temp_k == pytest.approx(290.0 * K_HOT)
    # a design declared at 27 C lands on 125 C exactly
    at27 = make_pll("spll_100m_8g", {"sampler.temp_k": "300.15"})
    assert apply_corner(at27, HOT).cfg.sampler.temp_k == pytest.approx(398.15)
    assert apply_corner(at27, TT).cfg.sampler.temp_k == 300.15


# ------------------------------------------------------------------- CORNERF0
ILCM, MDLL = "ilcm_250m_12g", "mdll_150m_2p4g"


def _spur(pll, **kw):
    return pll.analyze(**kw).spurs_analytic


def test_ilcm_analyze_reads_the_oscillator_frequency():
    """osc.f0 - fout is the free-running error in the engine; analyze() did
    not read osc.f0 at all.  FTL off, 36 MHz low: -16.83 dBc analytic,
    -15.9 dBc in the run -- and an empty spur table before."""
    off = make_pll(ILCM, {"osc.f0": "11.964e9", "ftl": "false"})
    th = injection_spur_dbc(2 * np.pi * 36e6 / 250e6, 0.6)
    assert _spur(off)["inj_spur_ref_offset"] == pytest.approx(th, abs=1e-9)
    assert th == pytest.approx(-16.83, abs=0.01)
    # the argument adds to it, with the meaning simulate() gives the same name
    same = make_pll(ILCM, {"ftl": "false"})
    assert _spur(same, f_free_error=-36e6) == _spur(off)
    assert _spur(off, f_free_error=+36e6) == {}
    sim = off.simulate(60_000, seed=1)
    assert sim.extra["slips"] == 0
    assert sim.spurs_fft[250e6] == pytest.approx(th, abs=1.5)       # -15.9 measured
    assert any("is not tracked out by anything" in n for n in off.analyze().notes)


def test_the_ftl_takes_the_error_out_in_both_domains():
    """Corner f0 = 0.97 is 360 MHz at 12 GHz against a 75 MHz lock range.
    The run slips 11744 cycles, the FTL pulls it in, and it ends on the
    nominal loop.  analyze() gave the nominal figures and not a word."""
    nominal = make_pll(ILCM).analyze()
    low = make_pll(ILCM, {"osc.f0": "11.64e9"})
    ar = low.analyze()
    assert ar.jitter_fs == nominal.jitter_fs and ar.spurs_analytic == {}
    said = [n for n in ar.notes if n not in nominal.notes]
    assert len(said) == 1
    assert "free-running error -360 MHz" in said[0]
    assert "taken out by the frequency-tracking loop (ftl)" in said[0]
    assert "4.8x the +/-75 MHz realignment bound" in said[0]
    sim = low.simulate(60_000, seed=1)
    assert sim.extra["slips"] > 1000                                # 11744
    left = np.mean(sim.freq_out[-15_000:]) - low.cfg.fout
    assert abs(left) < 5 * low.cfg.ftl_f_lsb                        # +1075 Hz
    # the same error with nothing to track it: out of lock, and said so
    lost = make_pll(ILCM, {"osc.f0": "11.64e9", "ftl": "false"}).analyze()
    assert any("cannot hold lock" in n and "nothing in this configuration tracks" in n
               for n in lost.notes)
    assert lost.spurs_analytic["inj_spur_ref_offset"] == pytest.approx(3.17, abs=0.01)


def test_f_free_error_means_the_same_thing_in_both_domains():
    """analyze(f_free_error=2 MHz) returned -41.9 dBc on a loop whose FTL
    removes exactly that error -- the run of the same call has no spur."""
    stock = make_pll(ILCM)
    assert _spur(stock, f_free_error=2e6) == {}
    assert any("+2 MHz" in n and "taken out" in n
               for n in stock.analyze(f_free_error=2e6).notes)
    frozen = make_pll(ILCM, {"ftl": "false"})
    assert _spur(frozen, f_free_error=2e6)["inj_spur_ref_offset"] == pytest.approx(-41.94, abs=0.01)


def test_the_ftl_detector_offset_is_the_spur_it_leaves():
    """The FTL nulls the drift it measures.  1 ps of detector offset parks
    the loop at -beta*fout*fref*t = -1.8 MHz (the run: -1.799 MHz) and that
    is a -42.9 dBc spur (the run: -41.9); timing_cal removes it."""
    pll = make_pll(ILCM, {"ftl_det_offset_s": "1e-12"})
    c = pll.cfg
    resid = c.residual_error_hz(0.0)
    assert resid == pytest.approx(-1.8e6)
    th = injection_spur_dbc(2 * np.pi * resid / c.fref, c.beta)
    ar = pll.analyze()
    assert ar.spurs_analytic["inj_spur_ref_offset"] == pytest.approx(th, abs=1e-9)
    assert any("FTL detector offset +1 ps parks the loop -1.8 MHz off" in n for n in ar.notes)
    sim = pll.simulate(60_000, seed=1)
    assert np.mean(sim.freq_out[-15_000:]) - c.fout == pytest.approx(resid, rel=0.02)
    assert sim.spurs_fft[250e6] == pytest.approx(th, abs=1.5)
    cal = make_pll(ILCM, {"ftl_det_offset_s": "1e-12", "timing_cal": "true"})
    assert cal.analyze().spurs_analytic == {}
    left = np.mean(cal.simulate(60_000, seed=1).freq_out[-15_000:]) - c.fout
    assert abs(left) < 20e3                                          # +4.3 kHz
    # the offset is only read through the FTL that has it
    assert make_pll(ILCM, {"ftl_det_offset_s": "1e-12", "ftl": "false"}).analyze() \
        .spurs_analytic == {}


def test_mdll_tuning_word_takes_the_error_out():
    """The word moved -20 LSB for a 2 MHz error and analyze() reported, in
    the same result, the -37.5 dBc spur of that error left in place."""
    stock = make_pll(MDLL)
    ar = stock.analyze(f_free_error=2e6)
    assert ar.spurs_analytic == {}
    assert any("taken out by the tuning word (-20 LSB)" in n for n in ar.notes)
    low = make_pll(MDLL, {"osc.f0": "2.398e9"})
    assert low.analyze().spurs_analytic == {}
    assert any("free-running error -2 MHz" in n and "(+20 LSB)" in n
               for n in low.analyze().notes)
    sim = low.simulate(60_000, seed=1)
    assert sim.ctrl[-1] == pytest.approx(20.0, abs=1.0)              # +19.7
    assert abs(np.mean(sim.freq_out[-15_000:]) - low.cfg.fout) < 50e3


def test_mdll_frozen_or_railed_word_leaves_a_spur():
    th = injection_spur_dbc(2 * np.pi * 2e6 / 150e6, 1.0)
    frozen = make_pll(MDLL, {"osc.f0": "2.398e9", "tune_ki_lsb": "0"})
    assert frozen.analyze().spurs_analytic["ref_spur"] == pytest.approx(th, abs=1e-9)
    assert th == pytest.approx(-37.50, abs=0.01)
    assert frozen.simulate(60_000, seed=1).spurs_fft[150e6] == pytest.approx(th, abs=1.5)
    # the word needs +20 LSB and stops at +10: half the error stays
    railed = make_pll(MDLL, {"osc.f0": "2.398e9", "osc.v_min": "-10", "osc.v_max": "10"})
    assert railed.cfg.residual_error_hz(-2e6) == pytest.approx(-1e6)
    ar = railed.analyze()
    half = injection_spur_dbc(2 * np.pi * 1e6 / 150e6, 1.0)          # -43.52
    assert ar.spurs_analytic["ref_spur"] == pytest.approx(half, abs=1e-9)
    assert any("limited at v_max=10" in n for n in ar.notes)
    assert not any("taken out" in n for n in ar.notes)
    assert railed.simulate(60_000, seed=1).spurs_fft[150e6] == pytest.approx(half, abs=1.5)


@pytest.mark.parametrize("name,tracker", [(ILCM, "frequency-tracking loop (ftl)"),
                                          (MDLL, "tuning word")])
def test_the_corner_table_shows_the_f0_axis(name, tracker):
    """The row is rightly the nominal one -- the tracking loop lands there --
    and it used to be indistinguishable from an axis nothing read."""
    rows = corner_report(make_pll(name), [TT, Corner("slow", f0=0.97)])
    assert rows[0].corner_notes == []
    assert rows[1].jitter_fs == rows[0].jitter_fs
    assert len(rows[1].corner_notes) == 1 and tracker in rows[1].corner_notes[0]
    assert corner_table(rows).splitlines()[-1].startswith("slow: free-running error")


def test_corner_notes_are_what_the_corner_added():
    """Under the table: only what analyze() says at the corner and not of
    the design as given.  The FF corner's saturating TDC was in the row's
    notes all along and in nothing a person was shown."""
    rows = corner_report(make_pll("adpll_100m_10p05g"))
    by = {r.corner: r for r in rows}
    assert by["TT_27C"].corner_notes == []
    assert any("saturates every cycle" in n for n in by["FF_-40C_1.1V"].corner_notes)
    nominal = make_pll("adpll_100m_10p05g").analyze().notes
    for r in rows:
        assert not set(r.corner_notes) & set(nominal)
        assert all(n in r.notes or n.startswith("vdd ") for n in r.corner_notes)


def test_cli_corner_report_carries_the_notes(capsys):
    from pllsim.cli import main
    assert main(["corners", ILCM, "--json"]) == 0
    rows = {r["corner"]: r for r in json.loads(capsys.readouterr().out)["rows"]}
    assert rows["TT_27C"]["corner_notes"] == []
    ss = rows["SS_125C_0.9V"]["corner_notes"]
    # the kvco statement came with the form-hiding change
    # (tests/test_dial_audit_forms.py): the axis scales an osc.gain no
    # equation of the ILCM contains
    assert len(ss) == 3 and ss[0].startswith("kvco x0.75: scales osc.gain")
    assert ss[1].startswith("vdd 0.9 x 1 V nominal")
    assert "free-running error -360 MHz" in ss[2]
    assert main(["corners", ILCM]) == 0
    assert "SS_125C_0.9V: vdd 0.9" in capsys.readouterr().out


def test_no_stock_figure_or_note_moves():
    """osc.f0 = fout and no detector offset in every ILCM/MDLL preset, and
    290 K in every block: the change is silent on the shipped designs."""
    for name, make in presets.ALL_PRESETS.items():
        cfg = make().cfg
        if type(cfg).__name__ in ("ILCMConfig", "MDLLConfig"):
            assert cfg.osc.f0 == cfg.fout, name
            assert not any("free-running error" in n for n in make().analyze().notes), name
        for block in ("cp", "sampler"):
            if getattr(cfg, block, None) is not None:
                assert getattr(cfg, block).temp_k == 290.0, name
    assert all(r.corner_notes == [] for r in corner_report(make_pll(ILCM), [TT]))
    assert [c.name for c in STANDARD_CORNERS if c.vdd != 1.0] == ["SS_125C_0.9V", "FF_-40C_1.1V"]
