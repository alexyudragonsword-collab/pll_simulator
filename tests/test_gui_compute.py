"""Every Streamlit page's COMPUTE path, not just its render path.

test_gui_smoke covers "the page imports and lays out".  That passes for a page
whose button raises the moment it is pressed, which is the failure the ILCM
time-domain bug actually was: both GUIs rendered fine and only the button was
broken.  These press the buttons.
"""
from pathlib import Path

import pytest

from tests._require import require_module

st = require_module("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from pllsim.webgui import package_dir  # noqa: E402

GUI = package_dir()


def _run(page: str, timeout: float = 300, minimal: bool = True) -> AppTest:
    at = AppTest.from_file(str(Path(GUI) / "pages" / page), default_timeout=timeout)
    at.run()
    assert not at.exception, f"{page} failed to render: {at.exception}"
    return _turn_workload_down(at) if minimal else at


def _turn_workload_down(at: AppTest) -> AppTest:
    """Set every numeric control to its minimum before pressing anything.

    These tests ask "does the button work", not "is the answer accurate", and
    the pages default to production run lengths -- 40 chips of 150k cycles on
    the Monte Carlo page alone.  Left at the defaults this file costs three
    minutes per CI job, twice per push, out of a metered budget.  Minimum
    settings exercise exactly the same code path.
    """
    for _ in range(len(at.number_input)):
        changed = False
        for ni in at.number_input:
            lo = getattr(ni, "min", None)
            if lo is not None and ni.value != lo:
                at = ni.set_value(lo).run()
                changed = True
                break
        if not changed:
            break
    return at


def _press(at: AppTest, label_part: str) -> AppTest:
    for b in at.button:
        if label_part.lower() in str(b.label).lower():
            out = b.click().run()
            assert not out.exception, f"'{b.label}' raised: {out.exception}"
            return out
    raise AssertionError(f"no button matching {label_part!r}; "
                         f"have {[str(b.label) for b in at.button]}")


def _press_key(at: AppTest, key: str) -> AppTest:
    """Press by widget key, for pages whose labels are localized.

    The Spurs page defaults to Chinese, so matching on English text there
    would silently skip the very buttons this file exists to exercise -- but
    pressing by *position* is worse: adding the reference-spur button shifted
    every later index, and the channel-sweep test went on passing while
    pressing something else entirely.  A key is stable against both.
    """
    found = [b for b in at.button if b.key == key]
    assert found, f"no button keyed {key!r}; have {[b.key for b in at.button]}"
    out = found[0].click().run()
    assert not out.exception, f"'{found[0].label}' raised: {out.exception}"
    return out


def _produced_output(at: AppTest) -> bool:
    """Something computed landed on the page.

    AppTest exposes no accessor for st.pyplot, so a chart-only page is checked
    through the text that accompanies it rather than the figure itself.
    """
    return bool(at.dataframe or at.metric or at.table or at.caption
                or at.markdown or at.text or at.success or at.info)


def test_workbench_simulate_runs():
    """The button that was broken for ILCM/MDLL for three releases."""
    at = _run("1_Workbench.py")
    out = _press(at, "Run simulate")
    assert out.metric or out.dataframe


def test_workbench_analyze_shows_the_ipn_breakdown():
    at = _run("1_Workbench.py")
    out = _press(at, "Run analyze")
    rows = [r for df in out.dataframe for r in _rows_of(df)]
    shares = [r["share [%]"] for r in rows if "share [%]" in r]
    assert shares, f"no IPN breakdown table: {rows[:2]}"
    assert sum(shares) == pytest.approx(100.0, abs=0.3)


@pytest.mark.parametrize("arch", ["ilcm_250m_12g", "mdll_150m_2p4g"])
def test_workbench_simulates_the_injection_locked_pair(arch):
    """These name their start-offset keyword differently from the rest, which
    is exactly how they came to be un-runnable from both GUIs."""
    at = _run("1_Workbench.py")
    at.selectbox[0].select(arch).run()
    out = _press(at, "Run simulate")
    assert not out.exception


def test_workbench_says_what_an_adpll_record_is():
    """Issue #94: the run's note about its own record reaches the page, next
    to the plot that draws the model of that record."""
    at = _run("1_Workbench.py")
    at.selectbox[0].select("adpll_100m_10p05g").run()
    out = _press(at, "Run simulate")
    assert not out.exception
    told = [w.value for w in out.warning
            if "phase at the reference instants" in w.value]
    assert len(told) == 1 and "pn_sampled" in told[0], [w.value for w in out.warning]
    # and not on a loop whose record is its output
    at = _run("1_Workbench.py")
    at.selectbox[0].select("cppll_19p2m_4p8g").run()
    out = _press(at, "Run simulate")
    assert not [w for w in out.warning if "reference instants" in w.value]


def test_workbench_shows_when_the_dco_dither_is_not_white():
    """A DCO step typed four times coarser: the word moves 0.15 LSB and
    analyze() says dco_quant is not the white term it carries."""
    at = _run("1_Workbench.py")
    at.selectbox[0].select("adpll_100m_10p05g").run()
    out = _press(at, "Run analyze")
    shown = " ".join(str(getattr(e, "value", "")) for e in out.main)
    assert "dco_quant assumes a white quantization error" not in shown
    at.text_input(key="adpll_100m_10p05g:osc.gain").set_value("80000").run()
    out = _press(at, "Run analyze")
    shown = " ".join(str(getattr(e, "value", "")) for e in out.main)
    assert "moves 0.15 LSB RMS, under 0.3" in shown


def test_workbench_takes_a_phase_noise_table():
    """Issue #107: a table typed into the oscillator's last box replaces the
    Leeson triple in the model the page runs, and the page says so."""
    table = "10k -80, 100k -105, 1M -127, 10M -147, 100M -155"

    def jitter(out):
        return next(m.value for m in out.metric if "fs" in str(m.value))

    at = _run("1_Workbench.py")
    at.selectbox[0].select("spll_100m_8g").run()
    out = _press(at, "Run analyze")
    base = jitter(out)
    shown = " ".join(str(getattr(e, "value", "")) for e in out.main)
    assert "pn_table" not in shown
    at.text_input(key="spll_100m_8g:osc.pn_table").set_value(table).run()
    out = _press(at, "Run analyze")
    assert jitter(out) != base, base
    shown = " ".join(str(getattr(e, "value", "")) for e in out.main)
    assert "oscillator noise is read from pn_table (5 points" in shown
    assert "pn_floor_dbchz are not used" in shown
    # a table that is not one is refused with the reason, in place of the
    # traceback any unusable form value used to end this page in
    out = at.text_input(key="spll_100m_8g:osc.pn_table").set_value("10k -80 100k").run()
    assert not out.exception, [e.message for e in out.exception]
    assert any("do not make (offset_hz, l_dbchz) pairs" in e.value for e in out.error), \
        [e.value for e in out.error]
    assert all(b.disabled for b in out.button if str(b.label).startswith("Run "))
    out = at.text_input(key="spll_100m_8g:osc.pn_table").set_value(table).run()
    assert not out.error and not any(
        b.disabled for b in out.button if str(b.label).startswith("Run "))


def test_synthesis_solves_every_family():
    at = _run("2_Synthesis.py")
    for key in ("cp", "ss", "sp"):
        found = [b for b in at.button if b.key == key]
        assert found, f"no synthesis button for {key}"
        out = found[0].click().run()
        assert not out.exception, f"{key}: {out.exception}"


def test_spurs_predicts_and_simulates():
    at = _run("4_Spurs.py")
    a = _press_key(at, "predict")       # via the analyze() NTF
    assert a.dataframe or a.table
    b = _press_key(a, "measure")        # simulate and plot
    assert _produced_output(b)


def test_spurs_measured_spectrum_survives_an_adpll_preset():
    """This page's dropdown carries two ADPLL fractional presets, whose
    simulate() takes no fine_oversample.  The measured spectrum now offers
    an M box, so it has to route through simulate_kwargs or pressing the
    button on either preset raises TypeError.
    """
    at = _run("4_Spurs.py")
    names = list(at.selectbox[0].options)
    adpll = next(n for n in names if "adpll" in n)
    at = at.selectbox[0].select(adpll).run()
    # by key, never by index: a widget inserted above would silently
    # re-point an index-based lookup at the wrong box
    at.number_input(key="m_meas").set_value(128).run()
    out = _press_key(at, "measure")
    assert not out.exception, out.exception
    assert _produced_output(out)


def test_spurs_page_compares_the_reference_spur():
    """The reference spur needs an intra-period record, so this page could
    not show it at all until the M control existed."""
    at = _run("4_Spurs.py")
    names = list(at.selectbox[0].options)
    cp = next(n for n in names if n.startswith("cppll"))
    at = at.selectbox[0].select(cp).run()
    out = _press_key(at, "ref_spur")
    rows = [r for df in out.dataframe for r in _rows_of(df)]
    assert rows, "no comparison table"
    hit = [r for r in rows if "analytic [dBc]" in r and r["analytic [dBc]"] != "-"]
    assert hit, f"the charge-pump preset must have an analytic value: {rows}"


def _rows_of(df):
    v = df.value
    try:
        return v.to_dict("records")
    except AttributeError:
        return list(v)


def test_spurs_channel_sweep_follows_the_selected_preset():
    """The Streamlit sweep used to ignore the selection and always scan the
    first fractional preset, while the Qt one honoured it."""
    at = _run("4_Spurs.py")
    names = list(at.selectbox[0].options)
    assert len(names) > 1
    at = at.selectbox[0].select(names[-1]).run()
    out = _press_key(at, "sweep")
    blob = " ".join(str(m.value) for m in out.markdown) \
        + " ".join(str(c.value) for c in out.caption) \
        + " ".join(str(h.value) for h in out.subheader)
    # naming the swept preset is the assertion; "or out.dataframe" used to be
    # an escape hatch wide enough that pressing the wrong button still passed
    assert names[-1] in blob, \
        "the sweep must name the preset that is selected"


def test_modulation_runs_and_reports_evm():
    at = _run("6_Modulation.py")
    out = _press(at, "run")
    assert out.metric, "two-point modulation should report EVM"
    assert _produced_output(out)


def test_hop_settling_runs_both_buttons():
    at = _run("7_HopSettling.py")
    a = _press(at, "run hop")
    assert _produced_output(a)
    b = _press(a, "run statistics")
    assert _produced_output(b)


def test_drift_tracking_runs():
    at = _run("8_DriftTracking.py")
    out = _press(at, "run ramp")
    assert _produced_output(out)


def test_benchmarks_page_plots_an_ipn_pie():
    at = _run("11_Benchmarks.py")
    out = _press_key(at, "pie")
    rows = [r for df in out.dataframe for r in _rows_of(df)]
    shares = [r["share [%]"] for r in rows if "share [%]" in r]
    assert shares, f"no breakdown table: {rows[:2]}"
    assert sum(shares) == pytest.approx(100.0, abs=0.3)   # rounded to 0.1


def test_monte_carlo_runs():
    at = _run("9_MonteCarlo.py")
    out = _press(at, "monte carlo")
    assert _produced_output(out)


def test_export_writes_files():
    at = _run("10_Export.py")
    for ms in at.multiselect:
        if ms.options:
            ms.select(ms.options[0]).run()
            break
    out = _press(at, "export")
    assert not out.exception


def test_benchmarks_rerun_uses_presets_not_the_test_suite():
    """The packaged exe ships no tests/ directory, so this button used to be
    a guaranteed ModuleNotFoundError for anyone running the build."""
    at = _run("11_Benchmarks.py")
    out = _press(at, "re-run")
    assert out.dataframe


def test_fit_page_fits_a_synthetic_measurement(tmp_path):
    """Fit needs an upload, which AppTest cannot drive; check instead that
    the page's own model round-trips through the library it calls."""
    import numpy as np

    from pllsim.core.jitter import ldbc_from_sphi
    from pllsim.core.noise import LeesonOscillator
    from pllsim.fit import fit_leeson
    truth = LeesonOscillator.from_spot("vco", -120.0, 1e6, f_1f3=2e5,
                                       floor_dbchz=-158.0)
    f = np.logspace(3, 8, 200)
    got = fit_leeson(f, ldbc_from_sphi(truth.psd(f)))
    assert got is not None


def test_fit_page_says_what_the_locked_fit_did_not_find():
    """Issue #98.  The page's own synthetic example has no peak to read: the
    numbers come with the fit's note, as a warning, not beside nothing.
    (No upload needed after all -- the example is a checkbox that starts
    ticked.)"""
    def mode(at):
        (radio,) = [r for r in at.radio if any("Leeson" in o for o in r.options)]
        return radio

    at = _run("5_Fit.py", minimal=False)
    radio = mode(at)
    at = radio.set_value(next(o for o in radio.options if "locked" in o or "闭环" in o)).run()
    at = _press(at, "Fit")
    (shown,) = at.json
    assert "residual" in shown.value and "0.75 dB rms" in shown.value
    (warning,) = at.warning
    assert warning.value.startswith("no peaking above the plateau")
    assert "is that limit, not a measurement" in warning.value
    # the free-running fit of the same example carries its own note and
    # not the locked fit's.  (Until #107 it showed none: the example is a
    # locked spectrum, 22 dB rms from any Leeson curve, and the fit said
    # nothing about that.)
    radio = mode(at)
    at = radio.set_value(next(o for o in radio.options if "Leeson" in o)).run()
    at = _press(at, "Fit")
    (warning,) = at.warning
    assert warning.value.startswith("not a Leeson shape")


def test_fit_page_takes_a_window_for_the_leeson_fit():
    """Issue #107: f_min / f_max reach the library, and the page shows what
    the window left out -- the same rows and note the library returns."""
    from pllsim.appbridge import _fit_data
    from pllsim.fit import LEESON_CAVEAT, fit_leeson
    f, l, _ = _fit_data("")                     # the example every page opens with
    want = fit_leeson(f, l, f_min=2e6)
    at = _run("5_Fit.py", minimal=False)
    at.text_input(key="fit_f_min").set_value("2e6").run()
    at = _press(at, "Fit")
    (shown,) = at.json
    for label, text in want.deviation_rows():
        assert label in shown.value and text in shown.value, (label, shown.value)
    assert f"{want.pn_dbchz:.1f} dBc/Hz" in shown.value
    assert [w.value for w in at.warning] == want.notes
    assert want.notes[0].startswith("fitted on 78 of 248 points")
    # in whichever language the page is showing
    assert [c.value for c in at.caption if c.value in LEESON_CAVEAT]
    # a window that cannot be fitted is said on the page, not swallowed
    at.text_input(key="fit_f_min").set_value("3e7").run()
    at.text_input(key="fit_f_max").set_value("1e6").run()
    at = _press(at, "Fit")                      # _press refuses an exception
    (err,) = at.error
    assert "must be below f_max" in err.value and not at.json


def test_pn_units_page_converts_and_shows_both_conventions():
    """The page has no button: it converts on render, so a broken compute
    path shows up as an exception or as an empty metric row, not as a button
    that does nothing."""
    from pllsim.core.jitter import HALF_POWER_DB, convert_phase_noise

    at = _run("12_PNUnits.py", timeout=60)
    want = convert_phase_noise(10e9, deg=0.5)          # the page defaults
    shown = " ".join(m.value for m in at.metric)
    assert shown, "the page rendered no metrics"
    assert f"{want.jitter_fs:.6g}" in shown, shown
    assert f"{want.ipn_dbc_dsb:.4f}" in shown, shown
    # both conventions, side by side -- the page's entire reason to exist
    assert f"{want.ipn_dbc_ssb:.4f}" in shown, shown
    assert want.ipn_dbc_dsb - want.ipn_dbc_ssb == pytest.approx(HALF_POWER_DB)


def test_pn_units_page_switches_which_quantity_is_supplied():
    from pllsim.core.jitter import convert_phase_noise

    at = _run("12_PNUnits.py", timeout=60)
    at.selectbox[0].set_value("ipn_dbc_dsb").run()
    at.text_input[-1].set_value("-40").run()
    assert not at.exception, at.exception
    want = convert_phase_noise(10e9, ipn_dbc_dsb=-40.0)
    shown = " ".join(m.value for m in at.metric)
    assert f"{want.deg:.6g}" in shown, shown
    assert f"{want.jitter_fs:.6g}" in shown, shown


def test_pn_units_page_reports_bad_input_instead_of_crashing():
    at = _run("12_PNUnits.py", timeout=60)
    at.text_input[0].set_value("0").run()              # f0 = 0
    assert not at.exception, at.exception
    assert at.error, "a zero carrier produced no visible error"


def test_fom_page_computes_both_figures():
    """No button on this page either: it computes on render."""
    at = _run("13_FoM.py", timeout=60)
    shown = " ".join(m.value for m in at.metric)
    assert shown, "the page rendered no metrics"
    # defaults are 100 fs / 10 mW and -120 dBc/Hz at 1 MHz off 10 GHz / 10 mW
    assert "-250.00" in shown, shown          # 10*log10((1e-13)^2 * 10)
    assert "-190.00" in shown, shown


def test_fom_page_warns_that_l_is_single_sideband():
    """This package stores S_phi; the formula wants L. Saying nothing here
    would hand the reader a silent 3 dB."""
    at = _run("13_FoM.py", timeout=60)
    warned = " ".join(w.value for w in at.warning)
    assert "3.0103" in warned, warned


def test_fom_page_reports_bad_power_instead_of_crashing():
    at = _run("13_FoM.py", timeout=60)
    at.text_input[1].set_value("0").run()      # PLL power
    assert not at.exception, at.exception
    assert at.error, "zero power produced no visible error"


def test_workbench_offers_bool_fields_as_checkboxes():
    # the form is generated from enumerate_fields; a bool that reaches the
    # page as a text box would round-trip "false" as a string the user edits
    at = _run("1_Workbench.py")
    keys = [c.key for c in at.checkbox]
    assert any(k and k.endswith(":divider_retimed") for k in keys), keys
