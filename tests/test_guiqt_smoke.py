"""Desktop GUI smoke: instantiate every page offscreen, run computations.

Skipped automatically when PySide6 is absent (pip install pllsim[guiqt]).
QT_QPA_PLATFORM=offscreen renders without a display server; the compute
half of each page is exercised synchronously (the same functions the
worker threads call).
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from tests._require import require_module

QtWidgets = require_module(
    "PySide6.QtWidgets",
    reason="PySide6 not installed or system GL libraries missing")
QApplication = QtWidgets.QApplication


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_main_window_builds_all_pages(app):
    from pllsim.guiqt.app import PAGES, MainWindow
    win = MainWindow()
    assert win.stack.count() == len(PAGES) == 13
    for i in range(win.stack.count()):
        win.nav.setCurrentRow(i)
        assert win.stack.currentIndex() == i
    win.deleteLater()


def test_workbench_analyze_and_render(app):
    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("spll_frac_52m_6p253g")
    ar = page.compute_analyze()               # same fn the worker runs
    assert 100 < ar.jitter_fs < 400
    page.render_analyze(ar)                   # renders without raising
    assert page._a_lay.count() > 0
    page.deleteLater()


def test_workbench_analyze_shows_the_ipn_breakdown(app):
    """Every preset's linear model gets the pie, not only the benchmarks."""
    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("ilcm_250m_12g")   # only three sources
    ar = page.compute_analyze()
    page.render_analyze(ar)
    assert sum(s for _k, s, _j in ar.ipn_shares()) == pytest.approx(1.0)
    assert page._a_lay.count() >= 2, "curve, pie and share table expected"
    page.deleteLater()


def test_workbench_says_what_an_adpll_record_is(app):
    """Issue #94: the note about the record is on the page, and the plot
    beside it carries the model of that record as well as of the output."""
    from PySide6.QtWidgets import QLabel

    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("adpll_100m_10p05g")
    page.n_cycles.setValue(30_000)
    ar, sim = page.compute_sim()
    page.render_sim((ar, sim))
    labels = [w.text() for w in page.findChildren(QLabel)]
    told = [t for t in labels if "phase at the reference instants" in t]
    assert len(told) == 1 and "pn_sampled" in told[0], labels[-8:]
    # the figures the page is showing, through the canvases that hold them
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    drawn = [ln.get_label() for cv in page.findChildren(FigureCanvasQTAgg)
             for ax in cv.figure.axes for ln in ax.get_lines()]
    assert "total (linear model)" in drawn, drawn
    assert any("reference instants" in str(x) for x in drawn), drawn
    page.deleteLater()


def test_workbench_shows_when_the_dco_dither_is_not_white(app):
    from PySide6.QtWidgets import QLabel

    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("adpll_100m_10p05g")
    page.render_analyze(page.compute_analyze())
    assert not [w for w in page.findChildren(QLabel)
                if "dco_quant assumes" in w.text()]
    page.form._edits["osc.gain"].setText("80000")
    page.render_analyze(page.compute_analyze())
    told = [w.text() for w in page.findChildren(QLabel)
            if "dco_quant assumes" in w.text() and w.isVisibleTo(page)]
    assert len(told) == 1 and "moves 0.15 LSB RMS, under 0.3" in told[0], told
    page.deleteLater()


def test_workbench_form_overrides_flow(app):
    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("cppll_19p2m_4p8g")
    edit = page.form._edits["osc.pn_dbchz"]
    edit.setText("-116")
    ar = page.compute_analyze()
    ar0_jit = ar.jitter_fs
    edit.setText(page.form._initial["osc.pn_dbchz"])   # restore
    ar0 = page.compute_analyze()
    assert ar0_jit > ar0.jitter_fs            # worse VCO -> more jitter
    page.deleteLater()


@pytest.mark.fine_heavy
def test_workbench_fine_oversample_reaches_the_engine(app):
    """The spinbox has to change what the run measures, not just exist.

    With M = 1 the record has one control-voltage sample per reference edge
    and the reference spur is invisible; raising M is the whole reason the
    knob is there, so the test is that the spur table appears.
    """
    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("cppll_19p2m_4p8g")
    page.n_cycles.setValue(10_000)
    page.cb_noise.setChecked(False)
    page.form._edits["cp.mismatch_pct"].setText("5")

    page.fine_os.setValue(1)
    assert page.compute_sim()[1].spurs_fft == {}
    page.fine_os.setValue(128)
    assert page.compute_sim()[1].spurs_fft, "M > 1 must expose the ripple"
    page.deleteLater()


def test_workbench_says_what_a_coarse_m_costs_and_hides_what_it_misses(app):
    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("cppll_19p2m_4p8g")
    page.fine_os.setValue(0)
    assert page.fine_note.text() == ""
    page.fine_os.setValue(4)                  # far coarser than t_reset
    assert "MB" in page.fine_note.text()
    assert "under-resolved" in page.fine_note.text()
    # and an architecture with no analog control node says so instead
    page.preset.setCurrentText("adpll_100m_10p05g")
    page.fine_os.setValue(64)
    assert "no intra-period record" in page.fine_note.text()
    page.deleteLater()


def test_fit_page_takes_a_window_for_the_leeson_fit(app):
    """Issue #107: the two boxes reach the library; the table carries the
    window and both deviations, the labels the fit's note and the caveat."""
    from PySide6.QtWidgets import QLabel, QTableWidget

    from pllsim.appbridge import _fit_data
    from pllsim.fit import LEESON_CAVEAT, fit_leeson
    from pllsim.guiqt.page_analysis import FitPage
    f, l, _ = _fit_data("")
    want = fit_leeson(f, l, f_min=2e6)
    page = FitPage()
    page.f_min.setText("2e6")
    kind, fit = res = page.compute_fit()
    assert kind == "leeson" and fit.k == want.k and fit.n_points == 78
    page.render_fit(res)
    widgets = [page._body.itemAt(i).widget() for i in range(page._body.count())]
    (table,) = [w for w in widgets if isinstance(w, QTableWidget)]
    cells = {table.item(r, 0).text(): table.item(r, 1).text()
             for r in range(table.rowCount())}
    for label, text in want.deviation_rows():
        assert cells[label] == text
    labels = [w.text() for w in widgets if isinstance(w, QLabel)]
    assert labels == ["note: " + n for n in [*want.notes, LEESON_CAVEAT[1]]]
    assert labels[0].startswith("note: fitted on 78 of 248 points")
    # the curve is drawn over all the data, the window shaded
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    (canvas,) = page.findChildren(FigureCanvasQTAgg)
    (ax,) = canvas.figure.axes
    (line,) = [ln for ln in ax.get_lines() if ln.get_label() == "Leeson fit"]
    assert line.get_xdata()[0] == f[0] and len(ax.patches) == 1
    # without a window: no window row, and the example says what it is
    page.f_min.setText("")
    page.render_fit(page.compute_fit())
    widgets = [page._body.itemAt(i).widget() for i in range(page._body.count())]
    (table,) = [w for w in widgets if isinstance(w, QTableWidget)]
    assert "fit window" not in [table.item(r, 0).text() for r in range(table.rowCount())]
    labels = [w.text() for w in widgets if isinstance(w, QLabel)]
    assert labels[0].startswith("note: not a Leeson shape")
    page.f_min.setText("3e7")
    page.f_max.setText("1e6")
    with pytest.raises(ValueError, match="must be below f_max"):
        page.compute_fit()
    page.deleteLater()


def test_fit_page_says_what_the_locked_fit_did_not_find(app):
    """Issue #98.  The same example the web page and the phone open with:
    the locked fit's residual (this page did not show one) and its note."""
    from PySide6.QtWidgets import QLabel, QTableWidget

    from pllsim.guiqt.page_analysis import FitPage
    page = FitPage()
    page.mode.setCurrentText("locked spectrum")
    kind, fit = res = page.compute_fit()          # same fn the worker runs
    assert kind == "closed" and fit.notes
    page.render_fit(res)
    widgets = [page._body.itemAt(i).widget() for i in range(page._body.count())]
    (table,) = [w for w in widgets if isinstance(w, QTableWidget)]
    cells = {table.item(r, 0).text(): table.item(r, 1).text()
             for r in range(table.rowCount())}
    assert cells["residual"] == "0.75 dB rms" and cells["UGB est"] == "290 kHz"
    labels = [w.text() for w in widgets if isinstance(w, QLabel)]
    assert labels == ["note: " + n for n in fit.notes]
    assert labels[0].startswith("note: no peaking above the plateau")
    # the budget mode's notes were computed and never shown here either
    page.mode.setCurrentText("budget attribution")
    page.render_fit(page.compute_fit())
    widgets = [page._body.itemAt(i).widget() for i in range(page._body.count())]
    assert any(isinstance(w, QLabel) and w.text().startswith("note: ") for w in widgets)
    page.deleteLater()


@pytest.mark.fine_heavy
def test_spurs_page_compares_the_reference_spur(app):
    """The Spurs page could only ever show *fractional* spurs.

    The reference one lives inside a single reference period, so it needs the
    intra-period record that only the workbench could ask for.
    """
    from pllsim.guiqt.page_analysis import SpursPage
    page = SpursPage()
    page.preset.setCurrentText(
        next(n for n in [page.preset.itemText(i)
                         for i in range(page.preset.count())]
             if n.startswith("cppll")))
    page.fine_os.setValue(128)
    table, notes = page.compute_ref()          # same fn the worker runs
    assert table, "no comparison rows"
    assert any(r["analytic [dBc]"] != "-" for r in table), table
    assert any(r["measured [dBc]"] != "-" for r in table), table
    page.render_ref((table, notes))            # renders without raising
    assert page._body.count() > 0
    page.deleteLater()


@pytest.mark.fine_heavy
def test_spurs_page_says_why_a_sampling_loop_has_no_reference_spur(app):
    """"-" with a reason beside it is the answer, not a missing number."""
    from pllsim.guiqt.page_analysis import SpursPage
    page = SpursPage()
    page.preset.setCurrentText(
        next(n for n in [page.preset.itemText(i)
                         for i in range(page.preset.count())]
             if n.startswith("sspll")))
    page.fine_os.setValue(64)
    page._fine_hint()
    assert "MB" in page.fine_note.text()
    table, notes = page.compute_ref()
    assert all(r["analytic [dBc]"] == "-" for r in table), table
    assert any("pedestal" in n or "no charge" in n or "no analytic" in n
               for n in notes), notes
    page.deleteLater()


def test_spurs_measured_spectrum_survives_an_adpll_preset(app):
    """Two of this page's own seven fractional presets are ADPLLs, whose
    simulate() takes no fine_oversample -- and the page passed M straight in,
    so pressing "Simulate + plot spectrum" on either raised
    "ADPLL.simulate() got an unexpected keyword argument 'fine_oversample'".
    Mutation: drop simulate_kwargs from compute_measure and this goes red.
    """
    from pllsim.guiqt.page_analysis import SpursPage
    page = SpursPage()
    page.MEASURE_CYCLES = 4_000
    names = [page.preset.itemText(i) for i in range(page.preset.count())]
    page.preset.setCurrentText(next(n for n in names if "adpll" in n))
    page.fine_os.setValue(128)
    page._fine_hint()
    assert "no intra-period record" in page.fine_note.text()
    sim, ar = page.compute_measure()            # used to raise TypeError
    page.render_measure((sim, ar))
    assert ar.jitter_fs > 0
    page.deleteLater()


@pytest.mark.fine_heavy
def test_spurs_measured_spectrum_reaches_past_the_reference_edge(app):
    """M is what puts the reference spur in this plot: without it the record
    is one sample per reference edge and nothing at fref can appear."""
    from pllsim.guiqt.page_analysis import SpursPage
    page = SpursPage()
    page.MEASURE_CYCLES = 20_000
    names = [page.preset.itemText(i) for i in range(page.preset.count())]
    page.preset.setCurrentText(next(n for n in names if n.startswith("cppll")))
    page.fine_os.setValue(64)
    sim, _ = page.compute_measure()
    from pllsim import presets
    fref = presets.ALL_PRESETS[page.preset.currentText()]().cfg.fref
    assert any(abs(f - fref) < 1e3 for f in sim.spurs_fft), sim.spurs_fft
    page.deleteLater()


def test_selector_page_flow(app):
    from pllsim.guiqt.page_design import SelectorPage
    page = SelectorPage()
    page.fref.setText("100e6")
    page.fout.setText("8e9")
    page.jmax.setText("120")
    # run the worker synchronously through the same code path
    from pllsim.selector import Requirement, select
    rep = select(Requirement(fref=100e6, fout=8e9, jitter_fs_max=120))
    assert rep.best is not None
    page.deleteLater()


def test_benchmarks_page_static(app):
    from PySide6.QtWidgets import QTableWidget

    from pllsim import presets
    from pllsim.guiqt.page_analysis import BenchmarksPage
    page = BenchmarksPage()
    # the table is built from the single source in presets, not a GUI-local
    # copy: a stale duplicate is how the published-vs-model numbers drifted
    rows = presets.benchmark_table()
    assert len(rows) == len(presets.BENCHMARKS) >= 8
    table = page.findChild(QTableWidget)
    assert table is not None
    assert table.rowCount() == len(rows)
    page.deleteLater()


# ---------------------------------------------------------------- dynamics
# These three pages hid their whole computation in a closure inside _go, so a
# test could reach the layout but never the code that runs when the button is
# pressed -- which is the failure this GUI has actually had.  Each now has a
# named compute()/render() pair, and these call exactly what the worker calls.
def test_modulation_page_computes_an_evm(app):
    from pllsim.guiqt.page_dynamics import ModulationPage
    page = ModulationPage()
    page.n_cyc.setText("60000")
    run = page.compute()                  # guiutil.ModulationRun since 2026-09
    assert 0.0 < run.evm["evm_pct"] < 100.0
    page.show_result(run)
    page.deleteLater()


def test_hop_settling_page_computes_and_renders(app):
    from pllsim.guiqt.page_dynamics import HopSettlingPage
    page = HopSettlingPage()
    page.n_cyc.setText("60000")
    page.hop.setText("-40e6")
    r = page.compute()
    assert r.f_to != 0.0
    page.show_result(r)
    page.deleteLater()


def test_hop_settling_page_computes_a_seed_population(app):
    """Settling is a yield quantity, so the page has a second button."""
    from pllsim.guiqt.page_dynamics import HopSettlingPage
    page = HopSettlingPage()
    page.n_cyc.setText("40000")
    page.n_seeds.setText("3")
    stats = page.compute_stats()
    assert stats["t_phase_s"].size == 3
    assert stats["p95_s"] >= stats["p50_s"]
    page.render_stats(stats)
    page.deleteLater()


def test_drift_page_computes_a_tracking_lag(app):
    from pllsim.guiqt.page_dynamics import DriftPage
    page = DriftPage()
    page.n_ramp.setText("20000")
    page.start.setText("30000")
    run = page.compute()                  # guiutil.DriftRun since 2026-09
    assert run.lag.size == 50_000
    assert run.peak_lag > 0.0, "a drifting gain must leave a tracking lag"
    page.show_result(run)
    page.deleteLater()


def test_benchmarks_page_plots_an_ipn_pie(app):
    """The table says whether the model matches the paper; the pie says
    which source to attack first.  Both live on this page now."""
    from pllsim import presets
    from pllsim.guiqt.page_analysis import BenchmarksPage
    page = BenchmarksPage()
    names = [page.pie_preset.itemText(i)
             for i in range(page.pie_preset.count())]
    assert len(names) == len(presets.BENCHMARKS) >= 8, names
    page.pie_preset.setCurrentText("bench_wu19_spll_frac_52m_6p253g")
    name, ar = page.compute_pie()             # same fn the worker runs
    assert name == "bench_wu19_spll_frac_52m_6p253g"
    assert sum(s for _k, s, _j in ar.ipn_shares()) == pytest.approx(1.0)
    page.render_pie((name, ar))               # renders without raising
    page.deleteLater()


def test_the_desktop_entry_point_is_importable(app):
    """`pllsim-gui` and the exe both go through app.main."""
    from pllsim.guiqt.app import main
    assert callable(main)


def test_every_figure_gets_its_own_navigation_toolbar(app):
    """Zoom is the feature; a toolbar bound to the wrong canvas is the bug.

    These stacks routinely hold two unrelated figures (the PN breakdown and
    its IPN pie), so "a toolbar exists" is not the property worth checking --
    "toolbar i drives canvas i, and only canvas i" is.  Mutation: parent both
    toolbars to the first canvas and the second assertion goes red.
    """
    import matplotlib.pyplot as plt

    from pllsim.guiqt.widgets import FigList

    fl = FigList()
    figs = []
    for xmax in (10.0, 20.0):
        fig, ax = plt.subplots()
        ax.plot([0, xmax], [0, 1])
        figs.append(fig)
    fl.set_figs(figs)

    assert len(fl.canvases()) == 2
    assert len(fl.toolbars()) == 2
    # constructed is not the same as shown: NavigationToolbar2QT parents
    # itself to the widget passed in, so findChildren finds a toolbar that
    # was never added to a layout and that the user cannot see.  Membership
    # in the parent's layout is what puts it on screen.
    for bar in fl.toolbars():
        lay = bar.parentWidget().layout()
        assert lay is not None and lay.indexOf(bar) >= 0, \
            "the toolbar exists but is in no layout -- invisible to the user"

    axes = [c.figure.axes[0] for c in fl.canvases()]
    original = [ax.get_xlim() for ax in axes]
    # record the home view the way the toolbar does on first interaction
    for bar in fl.toolbars():
        bar.push_current()

    # a zoom on the second figure only
    axes[1].set_xlim(1.0, 2.0)
    fl.toolbars()[1].home()
    assert axes[1].get_xlim() == pytest.approx(original[1]), \
        "toolbar 1 did not restore its own canvas -- it is bound elsewhere"

    # and the first figure must not have been touched by it
    axes[0].set_xlim(3.0, 4.0)
    fl.toolbars()[1].home()
    assert axes[0].get_xlim() == pytest.approx((3.0, 4.0)), \
        "toolbar 1 reached into canvas 0 -- the toolbars share a canvas"

    fl.deleteLater()


def test_the_toolbar_offers_the_controls_zooming_actually_needs(app):
    """`mode` is what matplotlib's own code reads to decide how a drag is
    interpreted, so entering the modes is the honest check -- an icon that
    exists but sets no mode zooms nothing.
    """
    import matplotlib.pyplot as plt

    from pllsim.guiqt.widgets import FigList

    fig, ax = plt.subplots()
    ax.plot([0, 1], [0, 1])
    fl = FigList()
    fl.set_figs([fig])
    bar = fl.toolbars()[0]

    bar.zoom()
    assert str(bar.mode) == "zoom rect", str(bar.mode)
    bar.zoom()                                  # toggles back off
    assert str(bar.mode) == ""
    bar.pan()
    assert str(bar.mode) == "pan/zoom", str(bar.mode)
    bar.pan()
    assert str(bar.mode) == ""
    fl.deleteLater()


def _drive(fl, fx, click=False):
    """Move (and optionally click) the real mouse-event path at abscissa fx."""
    import numpy as np
    from matplotlib.backend_bases import MouseButton, MouseEvent
    cur = fl.cursors()[0]
    line = max(cur.lines, key=lambda ln: len(ln.get_xdata()))
    x = np.asarray(line.get_xdata(), float)
    y = np.asarray(line.get_ydata(), float)
    i = int(np.argmin(np.abs(x - fx)))
    px, py = cur.ax.transData.transform((x[i], y[i]))
    name = "button_press_event" if click else "motion_notify_event"
    args = (MouseButton.LEFT,) if click else ()
    MouseEvent(name, cur.canvas, px, py, *args)._process()
    return cur, float(x[i])


def _pn_figlist():
    from pllsim import presets
    from pllsim.guiqt.widgets import FigList
    from pllsim.plotting import plot_pn_breakdown
    ar = presets.cppll_19p2m_4p8g().analyze()
    fl = FigList()
    fl.set_figs([plot_pn_breakdown(ar, None)])
    fl.resize(1100, 700)
    return fl, ar


def test_the_cursor_reads_the_curves_not_a_recomputation(app):
    """Every row must be the artist's own number at the cursor's abscissa.

    A readout that recomputes can drift from the drawn line by a little, which
    is unfalsifiable by eye and exactly the failure this project keeps paying
    for.  Mutation: have _values_at interpolate instead of taking the sample,
    or offset any row, and this goes red.
    """
    import numpy as np
    fl, ar = _pn_figlist()
    assert len(fl.cursors()) == 1
    cur, xs = _drive(fl, 1e6)
    rows = cur._values_at(xs)
    assert len(rows) == len(ar.pn_breakdown), [k for k, _ in rows]
    for label, value in rows:
        line = next(ln for ln in cur.lines if ln.get_label() == label)
        x = np.asarray(line.get_xdata(), float)
        y = np.asarray(line.get_ydata(), float)
        assert value == pytest.approx(y[int(np.argmin(np.abs(x - xs)))], abs=1e-9)
    assert [v for _k, v in rows] == sorted((v for _k, v in rows), reverse=True)
    fl.deleteLater()


def test_the_cursor_snaps_to_a_real_sample(app):
    """Halfway between two samples the crosshair must sit on one of them, not
    between: a readout at an abscissa the model never evaluated is a number
    nobody can reproduce.
    """
    import numpy as np
    fl, _ar = _pn_figlist()
    cur, _xs = _drive(fl, 3.3e5)
    drawn = float(cur._vline.get_xdata()[0])
    grid = np.asarray(cur.lines[0].get_xdata(), float)
    assert np.min(np.abs(grid - drawn)) == 0.0, drawn
    fl.deleteLater()


def test_a_reference_cursor_gives_delta_and_slope(app):
    """The slope is the point of the second cursor: -20 vs -30 dB/dec is how
    a flicker region is told from a thermal one, and by eye on a squeezed log
    axis that is a coin toss.
    """
    import numpy as np
    fl, _ar = _pn_figlist()
    cur, x_ref = _drive(fl, 1e6, click=True)
    assert cur.ref is not None and cur._rline.get_visible()
    # deliberately *not* a decade apart: with log10(x_now / x_ref) == 1 the
    # division by the decade span is invisible, and dropping it passed this
    # test until the pair was changed
    cur, x_now = _drive(fl, 3e6)
    text = cur._text.get_text()
    assert abs(np.log10(x_now / x_ref) - 1.0) > 0.3, "back to a decade apart"

    total = next(ln for ln in cur.lines if ln.get_label().startswith("total"))
    x = np.asarray(total.get_xdata(), float)
    y = np.asarray(total.get_ydata(), float)
    a = y[int(np.argmin(np.abs(x - x_ref)))]
    b = y[int(np.argmin(np.abs(x - x_now)))]
    want_slope = (b - a) / np.log10(x_now / x_ref)
    assert f"{b - a:+.2f} dB" in text, text
    assert f"{want_slope:+.1f} dB/dec" in text, (text, want_slope)

    # clicking again clears it, so the reference cannot be stranded
    _drive(fl, 3e6, click=True)
    assert cur.ref is None and not cur._rline.get_visible()
    fl.deleteLater()


def test_the_cursor_yields_to_the_toolbar(app):
    """While zoom is armed the drag belongs to the rubber band.  A cursor that
    also tracked it would repaint over the selection every mouse move.
    """
    fl, _ar = _pn_figlist()
    cur, _ = _drive(fl, 1e6)
    assert cur._text.get_visible()
    cur._text.set_visible(False)
    fl.toolbars()[0].zoom()                      # arm zoom-to-rect
    _drive(fl, 1e4)
    assert not cur._text.get_visible(), "the cursor drew while zoom was armed"
    fl.toolbars()[0].zoom()
    fl.deleteLater()


def test_a_pie_gets_no_cursor_and_the_stack_still_works(app):
    """A wedge has no coordinate system.  The workbench stacks the breakdown
    and its pie in one FigList, so this is the real arrangement, not a
    contrived one.
    """
    from pllsim import presets
    from pllsim.guiqt.widgets import FigList
    from pllsim.plotting import plot_ipn_pie, plot_pn_breakdown
    ar = presets.cppll_19p2m_4p8g().analyze()
    fl = FigList()
    fl.set_figs([plot_pn_breakdown(ar, None), plot_ipn_pie(ar)])
    assert len(fl.canvases()) == 2
    assert len(fl.cursors()) == 1, "the pie was given a cursor"
    fl.deleteLater()


def test_the_cursor_survives_the_function_that_made_it(app):
    """It is referenced only by its own matplotlib callbacks otherwise, and
    those are weak: the cursor would be collected the moment set_figs moved
    on, and then silently never fire again.
    """
    import gc
    fl, _ar = _pn_figlist()
    gc.collect()
    cur, _ = _drive(fl, 1e6)
    assert cur._text.get_text(), "the cursor was collected before it drew"
    fl.deleteLater()


@pytest.mark.parametrize("window_width", [1400, 1100, 900, 760])
def test_no_plot_title_runs_off_its_canvas(app, window_width):
    """Titles must fit the canvas at every width the workbench is usable at.

    The IPN pie anchors its legend outside the wedges, so tight_layout leaves
    the axes on the left ~70% of the figure -- and a title centred on *that*
    started at x = -77 px on a 666 px canvas, which the reader saw as
    "kdown @ 4.8 GHz".  Font sizes are absolute points, so this appears only
    once the figure is drawn narrower than the size it is laid out for, which
    is exactly what a Qt canvas does.

    Mutation: drop the `ax.title.set_x(...)` line in plot_ipn_pie and the
    1100 and 900 cases go red.
    """
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg

    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("cppll_19p2m_4p8g")
    page.render_analyze(page.compute_analyze())
    page.resize(window_width, 900)
    page.show()
    app.processEvents()

    canvases = page.findChildren(FigureCanvasQTAgg)
    assert canvases, "the workbench rendered no figures"
    for i, canvas in enumerate(canvases):
        fig = canvas.figure
        fig.canvas.draw()
        title = fig.axes[0].title
        if not title.get_text():
            continue
        bb = title.get_window_extent(fig.canvas.get_renderer())
        assert bb.x0 >= -0.5, (
            f"figure {i} title starts at x={bb.x0:.0f} on a {canvas.width()} px "
            f"canvas -- its left end is cut off: {title.get_text()[:40]!r}")
        assert bb.x1 <= canvas.width() + 0.5, (
            f"figure {i} title ends at x={bb.x1:.0f} past a {canvas.width()} px "
            f"canvas: {title.get_text()[:40]!r}")
    page.deleteLater()


def _type(qtest, edit, text):
    """Type into a QLineEdit the way a user does.

    Not `setText`: the page binds to `textEdited`, which Qt raises only for
    real input.  That distinction is the whole re-entrancy defence, so a test
    that used `setText` would be testing a different program -- and would
    still pass if the binding were switched to `textChanged`, which recurses.
    """
    edit.clear()
    qtest.keyClicks(edit, text)


def test_units_page_converts_in_every_direction(app):
    from PySide6.QtTest import QTest

    from pllsim.core.jitter import convert_phase_noise
    from pllsim.guiqt.page_tools import UnitsPage

    page = UnitsPage()
    _type(QTest, page.f0, "10e9")

    _type(QTest, page.deg, "0.5")
    want = convert_phase_noise(10e9, deg=0.5)
    assert float(page.jit.text()) == pytest.approx(want.jitter_fs, rel=1e-4)
    assert float(page.dsb.text()) == pytest.approx(want.ipn_dbc_dsb, rel=1e-4)

    # and back the other way: typing jitter must drive degrees, not sit there
    _type(QTest, page.jit, "225")
    want = convert_phase_noise(10e9, jitter_fs=225.0)
    assert float(page.deg.text()) == pytest.approx(want.deg, rel=1e-4)

    _type(QTest, page.dsb, "-40")
    want = convert_phase_noise(10e9, ipn_dbc_dsb=-40.0)
    assert float(page.deg.text()) == pytest.approx(want.deg, rel=1e-4)
    assert float(page.jit.text()) == pytest.approx(want.jitter_fs, rel=1e-4)
    page.deleteLater()


def test_units_page_shows_both_dbc_conventions(app):
    """The page's reason to exist: a reader must be able to see which
    convention a number is in without doing the 3 dB in their head."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from pllsim.core.jitter import HALF_POWER_DB
    from pllsim.guiqt.page_tools import UnitsPage

    page = UnitsPage()
    _type(QTest, page.deg, "0.5")
    shown = " ".join(lab.text() for lab in page.metrics.findChildren(QLabel))
    assert "dBc" in shown, shown
    ssb = float(page.dsb.text()) - HALF_POWER_DB
    assert f"{ssb:.4f}" in shown, (
        f"the SSB value {ssb:.4f} is not on the page: {shown!r}")
    page.deleteLater()


def test_units_page_recomputes_the_jitter_when_the_carrier_moves(app):
    """Degrees and dBc do not depend on f0; jitter does.  A page that left a
    stale jitter beside a new carrier would be worse than one that cleared
    it."""
    from PySide6.QtTest import QTest

    from pllsim.guiqt.page_tools import UnitsPage
    page = UnitsPage()
    _type(QTest, page.f0, "1e9")
    _type(QTest, page.deg, "0.5")
    at_1g = float(page.jit.text())
    _type(QTest, page.f0, "10e9")
    assert float(page.deg.text()) == pytest.approx(0.5, rel=1e-9)
    assert float(page.jit.text()) == pytest.approx(at_1g / 10.0, rel=1e-6)
    page.deleteLater()


def test_units_page_says_so_instead_of_showing_a_stale_number(app):
    from PySide6.QtTest import QTest

    from pllsim.guiqt.page_tools import UnitsPage
    page = UnitsPage()
    _type(QTest, page.deg, "0.5")
    assert page.jit.text()
    _type(QTest, page.deg, "-1")           # refused by the library
    assert page.jit.text() == "", "a rejected input left the old jitter up"
    assert "b3261e" in page.note.text(), page.note.text()
    page.deleteLater()


def test_units_page_warns_outside_the_small_angle_picture(app):
    from PySide6.QtTest import QTest

    from pllsim.guiqt.page_tools import UnitsPage
    page = UnitsPage()
    _type(QTest, page.deg, "0.5")
    assert "a15c00" not in page.note.text()
    _type(QTest, page.deg, "30")
    assert "a15c00" in page.note.text(), page.note.text()
    page.deleteLater()


def test_fom_page_computes_both_figures(app):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from pllsim.guiqt.page_tools import FomPage
    page = FomPage()

    # the published Dartizio'23 triple: 77 fs at 17.2 mW is -249.9 dB
    _type(QTest, page.p_jit, "77")
    _type(QTest, page.p_pwr, "17.2")
    shown = " ".join(w.text() for w in page.pll_metrics.findChildren(QLabel))
    assert "-249.9" in shown, shown

    # -120 dBc/Hz at 1 MHz off 10 GHz on 10 mW is exactly -190
    _type(QTest, page.v_f0, "10e9")
    _type(QTest, page.v_off, "1e6")
    _type(QTest, page.v_l, "-120")
    _type(QTest, page.v_pwr, "10")
    shown = " ".join(w.text() for w in page.vco_metrics.findChildren(QLabel))
    assert "-190.00" in shown, shown
    page.deleteLater()


def test_fom_page_optional_fields_stay_optional(app):
    """N and the tuning range are blank by default, and a blank field must
    not be read as zero -- which would be a division and a crash."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from pllsim.guiqt.page_tools import FomPage
    page = FomPage()
    assert page.p_n.text() == "" and page.v_ftr.text() == ""
    pll = " ".join(w.text() for w in page.pll_metrics.findChildren(QLabel))
    assert "FoM_N" not in pll, pll

    _type(QTest, page.p_n, "250")
    pll = " ".join(w.text() for w in page.pll_metrics.findChildren(QLabel))
    assert "FoM_N" in pll, pll
    page.deleteLater()


def test_fom_page_warns_about_the_sideband_convention(app):
    """The VCO FoM takes L, this package stores S_phi, and the gap is 3 dB.
    A page that did not say so would be handing over a silent error."""
    from pllsim.guiqt.page_tools import FomPage
    page = FomPage()
    note = page.vco_note.text()
    assert "single sideband" in note or "单边带" in note, note
    assert "3.0103" in note, note
    page.deleteLater()


def test_fom_page_reports_bad_input_instead_of_a_stale_number(app):
    from PySide6.QtTest import QTest

    from pllsim.guiqt.page_tools import FomPage
    page = FomPage()
    _type(QTest, page.p_pwr, "0")
    assert "b3261e" in page.pll_note.text(), page.pll_note.text()
    # read the layout, not findChildren: set_metrics calls deleteLater, and
    # the widgets stay findable until the event loop runs -- so findChildren
    # would report a cleared row as still populated
    lay = page.pll_metrics._lay
    left = [lay.itemAt(i).widget().text() for i in range(lay.count())
            if lay.itemAt(i).widget() is not None]
    assert not left, f"a stale FoM survived: {left}"
    page.deleteLater()


def test_config_form_offers_bool_fields_as_checkboxes(app):
    from pllsim import presets
    from pllsim.guiqt.widgets import ConfigForm
    form = ConfigForm(presets.ALL_PRESETS["cppll_19p2m_4p8g"]().cfg)
    assert "divider_retimed" in form._checks
    assert "divider_retimed" not in form._edits
    assert form.overrides() == {}                     # untouched -> nothing
    form._checks["divider_retimed"].setChecked(True)
    assert form.overrides() == {"divider_retimed": "true"}
    form._checks["divider_retimed"].setChecked(False)
    assert form.overrides() == {}


def test_workbench_takes_a_phase_noise_table(app, tmp_path):
    """Issue #107: the oscillator's table box drives the model, the notes
    say the Leeson boxes are unread, and a config file brings the table
    back as the same table."""
    from PySide6.QtWidgets import QLabel

    from pllsim.guiqt.page_workbench import WorkbenchPage
    table = "10k -80, 100k -105, 1M -127, 10M -147, 100M -155"
    page = WorkbenchPage()
    page.preset.setCurrentText("spll_100m_8g")
    base = page.compute_analyze()
    assert page.form._initial["osc.pn_table"] == ""
    page.form._edits["osc.pn_table"].setText(table)
    ar = page.compute_analyze()
    assert abs(ar.jitter_fs / base.jitter_fs - 1) > 0.02, (base.jitter_fs, ar.jitter_fs)
    page.render_analyze(ar)
    told = [w.text() for w in page.findChildren(QLabel)
            if "read from pn_table" in w.text() and w.isVisibleTo(page)]
    assert len(told) == 1 and "pn_floor_dbchz are not used" in told[0], told
    # the Leeson box is dead while the table is set
    page.form._edits["osc.pn_dbchz"].setText("-90")
    assert page.compute_analyze().jitter_fs == ar.jitter_fs
    page.form._edits["osc.pn_dbchz"].setText(page.form._initial["osc.pn_dbchz"])
    path = str(tmp_path / "tab.pllsim.json")
    assert page.save_config(path) == "spll_100m_8g"
    page.preset.setCurrentText("cppll_19p2m_4p8g")
    assert page.load_config_file(path) == "spll_100m_8g"
    assert page._pll().cfg.osc.table_points_pairs() == (
        (1e4, -80.0), (1e5, -105.0), (1e6, -127.0), (1e7, -147.0), (1e8, -155.0))
    assert page.compute_analyze().jitter_fs == ar.jitter_fs
    page.deleteLater()


def test_workbench_saves_and_loads_a_config_file(app, tmp_path):
    """Save -> load must bring the edit back as an edit, through the same
    handoff path the selector uses, and name the preset it rebuilds from."""
    from pllsim.guiqt.page_workbench import WorkbenchPage
    page = WorkbenchPage()
    page.preset.setCurrentText("cppll_19p2m_4p8g")
    page.form._edits["osc.pn_dbchz"].setText("-116")
    path = str(tmp_path / "wb.pllsim.json")
    assert page.save_config(path) == "cppll_19p2m_4p8g"
    page.preset.setCurrentText("spll_100m_8g")          # move away
    assert page.load_config_file(path) == "cppll_19p2m_4p8g"
    assert page.source_preset() == "cppll_19p2m_4p8g"
    assert page._pll().cfg.osc.pn_dbchz == -116.0
    assert "wb.pllsim.json" in page.info.text()
    page.deleteLater()
