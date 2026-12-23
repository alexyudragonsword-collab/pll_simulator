"""fit_closed_loop says when its estimators did not find what they need
(issue #98).

The estimators want a flat plateau and a visible peak, and return numbers
either way.  Two things are held here: that the residual means something
(it did not -- it read 1.7-5 dB on spectra the fit described exactly), and
that each note fires on the condition it names and stays quiet on a
spectrum the fit reads correctly.  The calibration family is the fit's own
template, where the truth is known.
"""
from __future__ import annotations

import json

import numpy as np
import pytest

from pllsim import appbridge, presets
from pllsim.fit import (
    PLATEAU_SLOPE_WARN_DB_DEC,
    RESIDUAL_WARN_DB,
    ZETA_RANGE,
    _ldbc,
    _sphi,
    _type2_h,
    fit_closed_loop,
)
from pllsim.guiutil import make_pll

F = np.logspace(3, 8, 600)
PLATEAU = 2.0 * 10.0 ** (-110.0 / 10.0)
FU = 1e6

_TAGS = (("no loop roll-off", "NOROLL"), ("the spectrum slopes", "TILT"),
         ("no peaking", "TOP"), ("peaking of", "BOTTOM"),
         ("the template is", "RESID"))


def tags(fit) -> set[str]:
    out = set()
    for note in fit.notes:
        (tag,) = [t for start, t in _TAGS if note.startswith(start)]
        out.add(tag)
    return out


def family(zeta: float, osc_db: float, tilt: float = 0.0) -> np.ndarray:
    """The fit's own template as a spectrum [dBc/Hz]: a plateau through a
    2nd-order type-II loop, a Leeson oscillator through 1-H.  ``osc_db`` is
    the oscillator's 1/f^2 level at the UGB against the plateau; ``tilt``
    slopes the plateau [dB/dec]."""
    h = _type2_h(F, FU, zeta)
    k2 = PLATEAU * 10.0 ** (osc_db / 10.0) * FU**2
    s = (PLATEAU * (F / FU) ** (tilt / 10.0) * np.abs(h) ** 2
         + (k2 / F**2 + k2 * 3e4 / F**3) * np.abs(1.0 - h) ** 2)
    return _ldbc(s)


def pm_of(zeta: float) -> float:
    v = np.sqrt(np.sqrt(1.0 + 4.0 * zeta**4) - 2.0 * zeta**2)
    return float(np.degrees(np.arctan(2.0 * zeta / v)))


def issue_spectrum():
    """The example issue #98 was filed with."""
    p = make_pll("spll_100m_8g")
    p.cfg.sampler.c_samp, p.cfg.sampler.gm_noise_a2hz = 2e-13, 2e-25
    p.cfg.osc.pn_dbchz, p.cfg.osc.gain = -93.0, 20e6
    a = p.analyze(np.logspace(4, np.log10(3e6), 2000))
    return a, 10.0 * np.log10(a.pn_breakdown["total"] / 2.0)


# ------------------------------------------------------------ the residual

def _residual_as_it_was(f, ldbc, fit) -> float:
    """What residual_db_rms was before: the skirt as seen *added* to the
    shaped plateau, over the whole record."""
    k3, k2, floor = fit.osc.k
    plateau = float(_sphi(np.array([fit.inband_dbchz]))[0])
    h = _type2_h(f, fit.f_ugb, fit.zeta)
    t = (plateau * np.abs(h) ** 2 + (k3 / f**3 + k2 / f**2) * np.abs(1.0 - h) ** 2
         + max(floor, 1e-40))
    return float(np.sqrt(np.mean((_ldbc(t) - ldbc) ** 2)))


@pytest.mark.parametrize("zeta,osc_db,was,now", [
    (0.6, -15.0, 2.30, 0.37), (0.8, -6.0, 2.28, 0.35), (1.0, -15.0, 2.60, 0.35),
    (3.0, -15.0, 2.65, 0.14)])
def test_a_spectrum_the_fit_reads_correctly_now_has_a_small_residual(zeta, osc_db, was, now):
    """Spectra from the template's own family, read to within 5 % in UGB:
    the residual was 2.3-2.7 dB -- over the threshold the issue proposes --
    because the skirt as seen already holds the plateau's roll-off and was
    added to it again."""
    l = family(zeta, osc_db)
    fit = fit_closed_loop(F, l)
    assert fit.f_ugb / FU == pytest.approx(1.0, abs=0.05)
    assert _residual_as_it_was(F, l, fit) == pytest.approx(was, abs=0.03)
    assert fit.residual_db_rms == pytest.approx(now, abs=0.03)
    assert "RESID" not in tags(fit)


def test_the_figures_themselves_did_not_move():
    """Only the residual and the notes are new.  The estimates on three
    stock spectra, as main printed them before this change."""
    want = {"cppll_19p2m_4p8g": (1.344, 1.359, -107.7, 0.00, 8.00),
            "cppll_frac_38p4m_6g": (1.942, 2.154, -111.0, 0.54, 1.67),
            "bench_gao09_sspll_55p25m_2p21g": (3.700, 4.299, -124.9, 0.84, 1.28)}
    for name, (fu, f3, inb, pk, zeta) in want.items():
        a = presets.ALL_PRESETS[name]().analyze()
        fit = fit_closed_loop(a.f, 10.0 * np.log10(a.pn_breakdown["total"] / 2.0))
        got = (round(fit.f_ugb / 1e6, 3), round(fit.f_3db / 1e6, 3),
               round(fit.inband_dbchz, 1), round(fit.peaking_db, 2), round(fit.zeta, 2))
        assert got == (fu, f3, inb, pk, zeta), name


# --------------------------------------------------------- the calibration

#: (zeta, oscillator at the UGB against the plateau [dB]) -> what was
#: measured: UGB fit/true, phase margin fit - true [deg], residual, notes
FAMILY = {
    (0.4, -15): (1.02, +3, 1.28, set()), (0.4, -6): (1.07, -1, 1.25, set()),
    (0.4, 0): (1.24, -9, 2.83, {"RESID"}), (0.4, 6): (1.69, -20, 5.40, {"TILT", "RESID"}),
    (0.6, -15): (1.01, +6, 0.37, set()), (0.6, -6): (1.04, +1, 0.33, set()),
    (0.6, 0): (1.21, -11, 1.43, {"TILT"}), (0.6, 6): (1.51, -24, 3.48, {"TILT", "RESID"}),
    (0.8, -15): (1.01, +8, 0.37, set()), (0.8, -6): (1.04, +4, 0.35, set()),
    (0.8, 0): (1.11, -6, 0.72, {"TILT"}), (0.8, 6): (1.28, -19, 1.94, {"TILT"}),
    (1.0, -15): (0.99, +11, 0.35, set()), (1.0, -6): (1.02, +9, 0.43, set()),
    (1.0, 0): (1.07, +3, 0.55, {"TILT"}), (1.0, 6): (1.14, -5, 0.78, {"TILT"}),
    (1.5, -15): (0.98, +6, 0.18, {"TOP"}), (1.5, -6): (1.00, +6, 0.21, {"TOP"}),
    (3.0, -15): (1.02, +2, 0.14, {"TOP"}), (3.0, 6): (0.98, +2, 0.16, {"TOP"}),
}


@pytest.mark.parametrize("zeta,osc_db", sorted(FAMILY))
def test_the_family_the_thresholds_were_set_on(zeta, osc_db):
    fu, dpm, resid, want = FAMILY[(zeta, osc_db)]
    fit = fit_closed_loop(F, family(zeta, float(osc_db)))
    assert fit.f_ugb / FU == pytest.approx(fu, abs=0.01)
    assert fit.pm_deg_est - pm_of(zeta) == pytest.approx(dpm, abs=1.0)
    assert fit.residual_db_rms == pytest.approx(resid, abs=0.03)
    assert tags(fit) == want, fit.notes


def test_what_the_calibration_says_in_one_place():
    """The sentences in fit.RESIDUAL_WARN_DB, as arithmetic on that table."""
    quiet = [v for (z, o), v in FAMILY.items() if z <= 1.0 and o <= -6]
    assert all(not v[3] for v in quiet)                       # no note at all
    assert max(abs(v[0] - 1) for v in quiet) < 0.071 and max(abs(v[1]) for v in quiet) <= 11
    assert (min(v[2] for v in quiet), max(v[2] for v in quiet)) == (0.33, 1.28)
    assert max(v[2] for v in quiet) < RESIDUAL_WARN_DB
    flagged = [v for v in FAMILY.values() if "RESID" in v[3]]
    assert len(flagged) == 3
    assert min(v[0] for v in flagged) >= 1.24 and min(abs(v[1]) for v in flagged) >= 9
    # a wrong fit the residual does not catch, and what does
    assert FAMILY[(0.8, 6)][1:] == (-19, 1.94, {"TILT"})
    # every case with the oscillator at or over the plateau and zeta <= 1
    # carries some note
    loud = [v for (z, o), v in FAMILY.items() if z <= 1.0 and o >= 0]
    assert len(loud) == 8 and all(v[3] for v in loud)


@pytest.mark.parametrize("osc_dbs,fewest,most,of", [
    ((-15.0, -6.0), 0, 30, 320),        # measured 22: read correctly, told so
    ((0.0,), 125, 150, 160),            # measured 137: the borderline
    ((6.0,), 160, 160, 160)])           # measured 160: none gets through
def test_half_a_db_of_instrument_noise_over_forty_seeds(osc_dbs, fewest, most, of):
    """How many spectra carry any note once the instrument adds 0.5 dB,
    zeta 0.4-1.0, forty seeds each.

    The table above is noiseless.  With noise the two ends hold: 298 of the
    320 the fit reads correctly get no note (the 22 are slope notes, 13 of
    them at zeta 1.0 / -6 dB where the slope sits just under its threshold),
    and all 160 with the oscillator 6 dB over the plateau get one.  With the
    two *equal* it is 137 of 160, and zeta 0.6 is the hole: 19 of 40, the UGB
    16-23 % high.  The windows are loose on purpose -- the counts are a
    property of the thresholds, not of these seeds."""
    noted = total = 0
    for zeta in (0.4, 0.6, 0.8, 1.0):
        for osc_db in osc_dbs:
            for seed in range(40):
                rng = np.random.default_rng(seed)
                fit = fit_closed_loop(F, family(zeta, osc_db) + rng.normal(0.0, 0.5, F.size))
                noted += bool(fit.notes)
                total += 1
    assert total == of and fewest <= noted <= most, noted


# ------------------------------------------------------- each note, alone

def test_the_issues_example_is_told_what_is_wrong_with_it():
    """True UGB 0.38 MHz, phase margin 79 deg; the fit reads 0.21 MHz and
    90.  The template fits this spectrum to 0.3 dB -- it looks exactly like
    a heavily damped loop with a lower corner -- so the residual cannot
    flag it, and the old one (5.5 dB) only did because it flagged
    everything.  What gives it away is that there is no peak."""
    a, l = issue_spectrum()
    fit = fit_closed_loop(a.f, l)
    assert (a.loop.f_ugb / 1e6, a.loop.pm_deg) == pytest.approx((0.381, 78.5), abs=0.05)
    assert fit.f_ugb / 1e6 == pytest.approx(0.209, abs=0.001)
    assert fit.zeta == ZETA_RANGE[1] and fit.pm_deg_est == pytest.approx(89.8, abs=0.1)
    assert _residual_as_it_was(a.f, l, fit) == pytest.approx(5.49, abs=0.01)
    assert fit.residual_db_rms == pytest.approx(0.31, abs=0.01)
    assert tags(fit) == {"TOP"}
    (note,) = fit.notes
    assert "is that limit, not a measurement" in note
    assert "an oscillator that takes over before it" in note
    assert "f_3db and f_ugb are not the loop's either" in note
    assert "+1.0 dB against the plateau at f_3db" in note


@pytest.mark.parametrize("tilt,measured", [(-6.0, -5.0), (2.0, 3.5), (4.0, 5.8)])
def test_a_sloping_plateau_is_named_with_its_slope(tilt, measured):
    fit = fit_closed_loop(F, family(0.6, -15.0, tilt=tilt))
    (note,) = [n for n in fit.notes if n.startswith("the spectrum slopes")]
    assert f"slopes {measured:+.1f} dB/dec" in note and "no flat in-band level" in note


@pytest.mark.parametrize("tilt", [-4.0, -2.0, 0.0])
def test_a_plateau_that_is_flat_enough_is_left_alone(tilt):
    """The slope is read below the loop's own peak, which adds about +1
    dB/dec there: -4 dB/dec of real tilt reads -3 and passes.  "A few dB per
    decade", as the issue put it, with that asymmetry."""
    fit = fit_closed_loop(F, family(0.6, -15.0, tilt=tilt))
    assert "TILT" not in tags(fit), fit.notes
    assert PLATEAU_SLOPE_WARN_DB_DEC == 3.0


def test_the_peak_of_a_clean_loop_is_not_mistaken_for_a_slope():
    """Read across the whole in-band window the flank of a zeta-0.6 peak is
    +3.4 dB/dec, and a textbook loop was told it had no plateau."""
    l = family(0.6, -6.0)
    fit = fit_closed_loop(F, l)
    assert tags(fit) == set()
    assert fit.peaking_db == pytest.approx(2.59, abs=0.05)
    s = _sphi(l)
    onset = 1.3 * FU
    whole = (onset / 10.0 <= F) & (onset / 2.0 >= F)
    assert np.polyfit(np.log10(F[whole]), 10.0 * np.log10(s[whole]), 1)[0] > 3.0


@pytest.mark.parametrize("zeta,peaking", [(0.15, 10.12), (0.10, 12.86)])
def test_more_peaking_than_the_range_holds_is_called_that(zeta, peaking):
    fit = fit_closed_loop(F, family(zeta, -15.0))
    assert fit.zeta == pytest.approx(ZETA_RANGE[0], rel=1e-9)
    (note,) = [n for n in fit.notes if n.startswith("peaking of")]
    assert f"peaking of {peaking:.1f} dB" in note and "bottom of the search range" in note
    assert "TOP" not in tags(fit)
    # and just inside the range it is a measurement again
    assert "BOTTOM" not in tags(fit_closed_loop(F, family(0.25, -15.0)))


def test_a_spectrum_with_no_roll_off_is_not_given_a_corner_silently():
    flat = np.full(F.size, -120.0) - 3.0 * np.log10(F / F[0])       # -3 dB/dec
    fit = fit_closed_loop(F, flat)
    (note,) = [n for n in fit.notes if n.startswith("no loop roll-off")]
    assert "no half decade falls faster than 12 dB/dec" in note
    assert f"assumed at the middle of the offset range ({F[F.size // 2]:.3g} Hz)" in note
    assert "not measured" in note


def test_too_few_points_is_a_different_sentence():
    """Eleven points that plainly roll off (the pasted example the phone
    page is tested with): nothing wrong with the loop, the running mean the
    slope is read on is five points wide."""
    pts = ((1e3, -92.0), (3e3, -101.5), (1e4, -109.0), (3e4, -112.5), (1e5, -113.0),
           (3e5, -113.5), (1e6, -118.0), (3e6, -128.0), (1e7, -138.0), (3e7, -146.0),
           (1e8, -150.0))
    f, l = (np.array(c) for c in zip(*pts, strict=True))
    fit = fit_closed_loop(f, l)
    (note,) = [n for n in fit.notes if n.startswith("no loop roll-off")]
    assert "only 11 points, too few to find one" in note
    assert "5-point running mean" in note and "falls faster" not in note


def test_a_template_that_is_not_the_spectrum_says_where():
    """The stock SSPLL, whose skirt has the sampler's notch in it.

    This was the stock ADPLL until 2026-12, at 5.5 dB.  What the note was
    pointing at there was real and was the model's: analyze() repeated the
    in-band plateau at fref (issue #94).  With the output's own spectrum the
    same fit reads 0.21 dB and has nothing to say.
    """
    a = presets.sspll_19p2m_4p8g().analyze()
    fit = fit_closed_loop(a.f, 10.0 * np.log10(a.pn_breakdown["total"] / 2.0))
    (note,) = [n for n in fit.notes if n.startswith("the template is")]
    assert "the template is 2.1 dB rms off the spectrum" in note
    adpll = presets.adpll_100m_10p05g().analyze()
    quiet = fit_closed_loop(adpll.f, 10.0 * np.log10(adpll.pn_breakdown["total"] / 2.0))
    assert quiet.residual_db_rms < 0.3
    assert not [n for n in quiet.notes if n.startswith("the template is")]
    assert "worst " in note and " dB at " in note
    assert "the damping not at all" in note


# ------------------------------------------------- what the stock loops get

#: every preset's own total, default offsets: residual and notes, measured.
#: Thirteen of eighteen have no peak to read; silence (three of them) is
#: not a verdict -- cppll_frac's phase margin reads 85 against a true 51.
CENSUS = {
    "cppll_19p2m_4p8g": (1.60, {"TOP"}),
    "cppll_frac_38p4m_6g": (1.62, set()),
    "sspll_19p2m_4p8g": (2.06, {"TOP", "RESID"}),
    "sspll_frac_19p2m_4p806g": (2.08, {"TOP", "RESID"}),
    "spll_100m_8g": (0.88, {"TOP"}),
    "spll_frac_52m_6p253g": (0.48, {"TOP"}),
    # the three ADPLLs read 5.53, 4.59 and 2.17 with RESID until issue #94:
    # the template was off a copy of the plateau at fref, not off the loop
    "adpll_100m_10p05g": (0.21, {"TOP"}),
    "adpll_bb_100m_10p05g": (0.67, {"TOP"}),
    "ilcm_250m_12g": (7.45, {"NOROLL", "TILT", "TOP", "RESID"}),
    "mdll_150m_2p4g": (0.41, {"TOP"}),
    "bench_gao09_sspll_55p25m_2p21g": (0.57, {"TILT"}),
    "bench_dartizio23_adpllbb_500m_9p2515g": (0.31, {"TOP"}),
    "bench_markulic16_sspll_40m_10p24g": (0.88, {"TILT"}),
    "bench_markulic16_sspll_frac_40m_10p25g": (0.90, {"TILT"}),
    "bench_wu19_spll_frac_52m_6p253g": (0.36, {"TOP"}),
    "bench_dadalt03_cppll_311m_2p488g": (0.45, {"TILT"}),
    "bench_helal09_ilcm_50m_3p2g": (7.89, {"NOROLL", "TILT", "TOP", "RESID"}),
    "bench_elshazly13_mdll_375m_1p5g": (11.17, {"NOROLL", "TILT", "TOP", "RESID"}),
}


def test_the_census_covers_every_preset():
    assert set(CENSUS) == set(presets.ALL_PRESETS)


@pytest.mark.parametrize("name", sorted(CENSUS))
def test_what_each_stock_spectrum_is_told(name):
    resid, want = CENSUS[name]
    a = presets.ALL_PRESETS[name]().analyze()
    fit = fit_closed_loop(a.f, 10.0 * np.log10(a.pn_breakdown["total"] / 2.0))
    assert fit.residual_db_rms == pytest.approx(resid, abs=0.03)
    assert tags(fit) == want, fit.notes


def test_silence_is_not_a_verdict():
    """The docstring's own caveat, as a number: a third-order loop whose
    peak is half hidden reads 85 deg against 51, and nothing here can know."""
    a = presets.cppll_frac_38p4m_6g().analyze()
    fit = fit_closed_loop(a.f, 10.0 * np.log10(a.pn_breakdown["total"] / 2.0))
    assert fit.notes == []
    assert (fit.pm_deg_est, a.loop.pm_deg) == pytest.approx((84.9, 51.1), abs=0.2)


# ------------------------------------------------------------- the bridge

def _bridge(text: str) -> dict:
    reply = json.loads(appbridge.call("fit", json.dumps({"text": text, "mode": "locked"})))
    assert reply["ok"], reply.get("error")
    return reply["result"]


def test_the_phone_is_told_too_and_in_this_order():
    """The fit's own notes first, the caveat that holds for every such fit
    last -- and the numbers beside them are the library's."""
    a, l = issue_spectrum()
    got = _bridge("\n".join(f"{x:.6g},{y:.4f}" for x, y in zip(a.f[::10], l[::10], strict=True)))
    assert got["result"]["UGB est [kHz]"] == pytest.approx(209.4, abs=0.2)
    assert got["result"]["residual [dB rms]"] == pytest.approx(0.30, abs=0.02)
    assert len(got["notes"]) == 2
    assert got["notes"][0].startswith("no peaking above the plateau")
    assert got["notes"][1].startswith("the skirt triple only upper-bounds")


def test_the_demo_every_front_end_opens_with_gets_its_note():
    got = _bridge("")
    assert got["demo"] and got["result"]["residual [dB rms]"] == pytest.approx(0.75, abs=0.02)
    assert [n.split(":")[0] for n in got["notes"][:-1]] == ["no peaking above the plateau"]
