"""The reference's close-in slope (issue #97).

``ref_pn_dbchz`` and ``ref_pn_fc`` described a floor with a 10 dB/dec rise
below one corner.  A crystal oscillator inside its resonator bandwidth
rises 20 to 30 dB/dec, so the model was right at the corner and short by
9.6 dB a decade below it -- in the part of the output spectrum the
reference owns.  ``ref_pn_slope`` is that rise, 10 by default.

Every number of the reference used here is made up.
"""
from __future__ import annotations

import numpy as np
import pytest

from pllsim import presets
from pllsim.arch.base import reference_source
from pllsim.core.noise import FlickerFloorPhase, fold_offset
from pllsim.guiutil import make_pll

# one preset per engine (the ADPLL has two phase detectors)
LOOPS = ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g", "spll_100m_8g",
         "adpll_100m_10p05g", "adpll_bb_100m_10p05g", "ilcm_250m_12g",
         "mdll_150m_2p4g"]


def test_the_table_the_issue_was_filed_with():
    f, fc = np.array([2e2, 6e2, 2e3, 6e3]), 2e3
    floor = FlickerFloorPhase.from_spot("r", -150.0).psd(f)

    def over_floor(slope):
        src = FlickerFloorPhase.from_spot("r", -150.0, fc, slope)
        return 10 * np.log10(src.psd(f) / floor)

    assert over_floor(10.0) == pytest.approx([10.41, 6.37, 3.01, 1.25], abs=0.005)
    assert over_floor(20.0) == pytest.approx([20.04, 10.83, 3.01, 0.46], abs=0.005)
    # "model low by": what a 10 dB/dec description gave away on a 20 dB/dec
    # source
    assert over_floor(20.0) - over_floor(10.0) == pytest.approx(
        [9.63, 4.46, 0.0, -0.79], abs=0.005)
    # 30 dB/dec, a decade down; and every slope pivots about the corner
    assert over_floor(30.0)[0] == pytest.approx(30.0, abs=0.01)
    for slope in (5.0, 10.0, 20.0, 30.0):
        assert over_floor(slope)[2] == pytest.approx(3.0103, abs=1e-4)


@pytest.mark.parametrize("name", list(presets.ALL_PRESETS))
def test_slope_ten_is_the_expression_it_always_was(name):
    """Bit for bit, not to a tolerance: 10 is the default of every config,
    and what it builds is the two-parameter source every published number
    came from.  (Whole runs against the commit before: all eighteen presets,
    every analyze() contribution and a 20k-cycle record, identical, compiled
    and interpreted.)"""
    c = presets.ALL_PRESETS[name]().cfg
    assert c.ref_pn_slope == 10.0
    f = np.logspace(1, 8, 400)
    src = reference_source(c)
    assert (src.name, src.unit, src.slope) == ("ref", "rad^2/Hz", 10.0)
    old = FlickerFloorPhase.from_spot("ref", c.ref_pn_dbchz, c.ref_pn_fc)
    assert np.array_equal(src.psd(f), old.psd(f))
    assert np.array_equal(src.psd(f), src.level * (1.0 + c.ref_pn_fc / f))


@pytest.mark.parametrize("name", LOOPS)
@pytest.mark.parametrize("slope", [20.0, 30.0])
def test_analyze_carries_the_slope(name, slope):
    """The reference's row in the breakdown, over the same row at 10 dB/dec,
    is the ratio of the two sources at every offset -- the loop's transfer
    cancels, so this is exact and it is the same statement for all six
    architectures."""
    fc = 2e5
    ov = {"ref_pn_fc": repr(fc)}
    a10 = make_pll(name, ov).analyze()
    a = make_pll(name, dict(ov, ref_pn_slope=repr(slope))).analyze()
    # the ADPLL's reference row is of the sequence of edges, which past
    # fref/2 repeats (issue #94): the ratio there is the sources' at the
    # folded offset -- the same statement, about the same thing
    f = fold_offset(a.f, a.sampled_fs) if a.sampled_fs else a.f
    want = (1 + (fc / f) ** (slope / 10)) / (1 + fc / f)
    assert a.pn_breakdown["ref"] / a10.pn_breakdown["ref"] == pytest.approx(want, rel=1e-12)
    assert want.max() > 100          # the grid does reach well under the corner
    # and nothing else in the budget moved
    for k in a.pn_breakdown:
        if k not in ("ref", "total"):
            assert np.array_equal(a.pn_breakdown[k], a10.pn_breakdown[k]), k


def _reference_alone(name, slope, floor="-165"):
    """What the reference's steeper rise adds to the output, in both domains.

    Two runs of one seed that differ in the slope alone: every other source
    draws the same numbers, so the difference of the two measured spectra is
    the reference path's and nothing else's.  That holds on loops whose
    other sources the model reads differently from the run (the MDLL's
    oscillator, the bang-bang detector's gain), which a comparison of totals
    would mix in.

    Returns per band, lowest first: (rise of the run over its 10 dB/dec
    twin [dB], measured difference over the model's reference difference
    [dB]).  Bands run from four resolution bins to the corner at fref/64.
    """
    fref = make_pll(name).cfg.fref
    ov = {"ref_pn_dbchz": floor, "ref_pn_fc": repr(fref / 64)}
    twin = dict(ov, ref_pn_slope=repr(slope))
    a0, s0 = make_pll(name, ov).analyze(), make_pll(name, ov).simulate(60_000, seed=1)
    a1, s1 = make_pll(name, twin).analyze(), make_pll(name, twin).simulate(60_000, seed=1)
    f = s0.f_psd
    edges = np.logspace(np.log10(4 * f[0]), np.log10(fref / 64), 4)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (f >= lo) & (f < hi)
        model = np.mean(np.interp(np.log10(f[m]), np.log10(a1.f), a1.pn_breakdown["ref"])
                        - np.interp(np.log10(f[m]), np.log10(a0.f), a0.pn_breakdown["ref"]))
        run = np.mean(s1.s_phi_psd[m] - s0.s_phi_psd[m])
        out.append((float(10 * np.log10(np.mean(s1.s_phi_psd[m]) / np.mean(s0.s_phi_psd[m]))),
                    float(10 * np.log10(run / model))))
    return out, s1


@pytest.mark.parametrize("name", LOOPS)
@pytest.mark.parametrize("slope", [20.0, 30.0])
def test_simulate_carries_the_slope(name, slope):
    """Measured, seed 1, lowest band: the run rises 3.9 to 11.7 dB over its
    10 dB/dec twin at 20 dB/dec and 14.9 to 24.3 dB at 30, and what it adds
    is the model's reference term within 0.55 dB (20) and 0.8 dB (30) on
    every loop.  Six of the seven 30 dB/dec figures sit on the high side,
    +0.3 to +0.8 (the MDLL -0.3): a Hann-windowed periodogram of a spectrum
    that steep, most likely -- not chased further."""
    if name == "ilcm_250m_12g" and slope == 30.0:
        # at this (made-up, loud) level the reference wanders 3.4 rad at the
        # output and the ILCM engine breaks: finding ILCMWRAP, pinned in
        # tests/test_field_dial.py.  One notch quieter it agrees
        bands, sim = _reference_alone(name, slope, floor="-168")
        assert sim.extra["slips"] == 0
    else:
        bands, _sim = _reference_alone(name, slope)
    rise, err = bands[0]
    assert rise > 3.5, bands                 # the reference is what is seen
    assert abs(err) < 1.0, bands
    rise2, err2 = bands[1]
    if rise2 > 3.0:
        assert abs(err2) < 1.0, bands


def test_the_close_in_level_is_the_one_configured():
    """Not a ratio this time: a 20 dB/dec reference, total against total, in
    the decade under the corner.  SSPLL because its two domains agree to
    half a dB with the stock reference too."""
    from pllsim.validation import compare_domains
    ov = {"ref_pn_dbchz": "-150", "ref_pn_fc": "3e5", "ref_pn_slope": "20"}
    c = compare_domains(make_pll("sspll_19p2m_4p8g", ov), n_cycles=100_000, seed=1,
                        band=(1e4, 3e5))
    assert c.worst_db < 1.0, c.bands
    # read against the 10 dB/dec description of the same source, the model
    # is 14.6 dB short at the low end of that band -- the error the issue
    # describes
    flat = make_pll("sspll_19p2m_4p8g", dict(ov, ref_pn_slope="10")).analyze()
    steep = make_pll("sspll_19p2m_4p8g", ov).analyze()
    lo = np.argmin(abs(steep.f - c.band_used[0]))
    gap = 10 * np.log10(steep.pn_breakdown["total"][lo] / flat.pn_breakdown["total"][lo])
    assert gap == pytest.approx(14.6, abs=0.2)


@pytest.mark.parametrize("name", LOOPS)
@pytest.mark.parametrize("bad", ["0", "-10"])
def test_a_slope_that_is_not_a_rise_is_refused(name, bad):
    pll = make_pll(name, {"ref_pn_slope": bad})
    with pytest.raises(ValueError, match="ref_pn_slope must be positive"):
        pll.analyze()
    with pytest.raises(ValueError, match="ref_pn_slope must be positive"):
        pll.simulate(2000, seed=1)


def test_the_field_reaches_the_forms_with_its_unit():
    from pllsim.guiutil import FIELD_INFO, enumerate_fields
    assert FIELD_INFO["ref_pn_slope"][0] == "dB/dec"
    for name in LOOPS:
        paths = [s.path for s in enumerate_fields(make_pll(name).cfg)]
        assert "ref_pn_slope" in paths, name
        # beside the corner it qualifies, not at the end of the form
        assert paths.index("ref_pn_slope") == paths.index("ref_pn_fc") + 1, name


def test_the_phone_reads_what_is_typed_into_it():
    """Through the bridge, as form text -- the path the Android page and,
    by the same make_pll, both desktop forms take.  A field that shows in a
    form and reaches nothing is this project's oldest bug."""
    import json

    from pllsim import appbridge

    def jitter(overrides):
        reply = json.loads(appbridge.call("analyze", json.dumps(
            {"preset": "sspll_19p2m_4p8g", "overrides": overrides})))
        assert reply["ok"], reply.get("error")
        return reply["result"]["jitter_fs"]

    assert jitter({}) == jitter({"ref_pn_slope": "10"}) == pytest.approx(167.52, abs=0.005)
    assert jitter({"ref_pn_slope": "20"}) == pytest.approx(173.76, abs=0.01)
    assert jitter({"ref_pn_slope": "30"}) == pytest.approx(247.93, abs=0.01)
    reply = json.loads(appbridge.call("analyze", json.dumps(
        {"preset": "sspll_19p2m_4p8g", "overrides": {"ref_pn_slope": "0"}})))
    assert not reply["ok"] and "ref_pn_slope must be positive" in reply["error"]


_LOW_END = "the lowest offset this record resolves"


@pytest.mark.parametrize("name", LOOPS)
def test_a_short_run_says_it_left_the_steep_part_out(name):
    """analyze() integrates from the band's lower edge; a run integrates
    from the lowest offset its record resolves.  With a flicker reference
    the difference is nothing and the run says nothing, as before.  With a
    steep one it is where the reference is largest, and a run that cannot
    reach it says so."""
    def low_end(slope):
        sim = make_pll(name, {"ref_pn_slope": slope}).simulate(20_000, seed=1)
        return [n for n in sim.notes if _LOW_END in n]

    assert low_end("10") == []
    for slope in ("20", "30"):
        (note,) = low_end(slope)
        assert f"rises {slope} dB/dec below 2e+04 Hz" in note and "reads low" in note


def test_the_run_length_the_note_asks_for_is_the_one_that_works():
    """sspll_19p2m_4p8g, 30 dB/dec: 247.9 fs from analyze(); 182.2 fs from
    100k cycles, which start at 2 kHz and say that 205000 would do; 252.3 fs
    from 205k cycles, which start at 999 Hz and say nothing."""
    ov = {"ref_pn_slope": "30"}
    model = make_pll("sspll_19p2m_4p8g", ov).analyze().jitter_fs
    short = make_pll("sspll_19p2m_4p8g", ov).simulate(100_000, seed=1)
    (note,) = [n for n in short.notes if _LOW_END in n]
    assert "from 2.05e+03 Hz" in note and "about 205000 cycles" in note
    assert short.jitter_fs / model == pytest.approx(0.735, abs=0.02)
    enough = make_pll("sspll_19p2m_4p8g", ov).simulate(205_000, seed=1)
    assert not [n for n in enough.notes if _LOW_END in n]
    assert enough.f_psd[0] < 1e3
    assert enough.jitter_fs / model == pytest.approx(1.0, abs=0.03)
