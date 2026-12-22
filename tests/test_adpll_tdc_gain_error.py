"""analyze() reads tdc.gain_error (dial audit, finding TDCGE).

Until 2026-12 the linear model of the TDC ADPLL did not read the field at
all: simulate() showed a -32.3 dBc spur at 600 kHz for a 5 % gain error on
the stock loop while analyze() returned no spur and called the TDC ideal.

What the model is, and what each test would catch:

* The TDC counts in true LSBs, the loop divides by the nominal codes per
  period, so the fractional phase u reads u/(1+ge): the detector is
  m(phi) = phi - A*frac(phi), A = ge/(1+ge).
* Deterministic part -- a sawtooth one period long, through the detector's
  *slope* 1/(1+ge).  Lines at fold(k*frac)*fref.
* Random part -- for noise the wraps restore the gain to 1 (E[wrap|delta] =
  A*delta), and add a sampled white error of variance A^2*E|delta|.

Every number asserted here was measured against simulate() first; the
tolerances are those measurements plus margin, not expectations.
"""
from __future__ import annotations

import re

import numpy as np
import pytest

from pllsim import presets
from pllsim.arch.adpll import ADPLL, ADPLLConfig, DLFConfig
from pllsim.blocks.oscillator import OscConfig
from pllsim.blocks.tdc import TDCConfig
from pllsim.calibration.gain_cal import TdcPeriodCal
from pllsim.core import boundaries
from pllsim.synth import design_adpll_dlf
from pllsim.validation import BOUNDARIES, BoundaryContext

PRESET = "adpll_100m_10p05g"
#: offsets between the 100 kHz-spaced lines of the stock channel (frac 0.503)
F_BETWEEN = np.array([3.5e5, 9.5e5, 2.15e6, 5.15e6, 9.95e6])


def _pll(ge=0.0, fout=None, inl=None):
    p = presets.ALL_PRESETS[PRESET]()
    p.cfg.tdc.gain_error = ge
    if fout is not None:
        p.cfg.fout = fout
        p.cfg.osc.f0 = round(fout, -8)
    if inl is not None:
        p.cfg.tdc.inl_sin = inl
    return p


def _predicted(ar):
    return {float(k.split("@")[1][:-2]): v
            for k, v in ar.spurs_analytic.items() if k.startswith("frac_spur@")}


def _lines_dbc(sim, fref, offsets, skip=100_000):
    """Read lines straight off the simulated phase record -- every offset
    asked for, not only the few simulate() tabulates in spurs_fft."""
    ph = sim.phase_err_out[skip:]
    w = np.hanning(ph.size)
    amp = np.abs(np.fft.rfft((ph - ph.mean()) * w)) / (np.sum(w) / 2.0)
    f = np.fft.rfftfreq(ph.size, 1.0 / fref)
    out = {}
    for f0 in offsets:
        i = int(np.argmin(np.abs(f - f0)))
        out[f0] = 20 * np.log10(np.max(amp[i - 3:i + 4]) / 2.0)   # beta/2
    return out


def _line_errors(pll, n=6, n_cycles=400_000, **sim_kw):
    """simulate - analyze [dB] on the n strongest predicted lines."""
    pred = _predicted(pll.analyze())
    top = sorted(pred, key=lambda f: -pred[f])[:n]
    assert len(top) >= 3, "analyze() predicted no fractional spur family"
    meas = _lines_dbc(pll.simulate(n_cycles, seed=1, **sim_kw),
                      pll.cfg.fref, top)
    return [meas[f] - pred[f] for f in top], pred


def _between_lines(pll, n_cycles=1_000_000, skip=200_000):
    """PSD of the simulated phase at F_BETWEEN, bins within 4 of a line
    left out -- the noise alone, which is what analyze()'s total is."""
    c = pll.cfg
    ph = pll.simulate(n_cycles, seed=1).phase_err_out[skip:]
    w = np.hanning(ph.size)
    spec = np.fft.rfft((ph - ph.mean()) * w)
    f = np.fft.rfftfreq(ph.size, 1.0 / c.fref)
    psd = 2.0 * np.abs(spec) ** 2 / (c.fref * np.sum(w ** 2))
    df = f[1]
    out = []
    for f0 in F_BETWEEN:
        band = (f > 0.9 * f0) & (f < 1.1 * f0)
        clear = np.abs(((f + 5e4) % 1e5) - 5e4) >= 4 * df
        out.append(np.mean(psd[band & clear]))
    return np.array(out)


# ------------------------------------------------------------------- spurs

@pytest.mark.parametrize("fout, ge, worst_dbc", [
    (None, 0.05, -32.3),          # the audit's evidence: 600 kHz, -32.3 dBc
    (None, -0.05, -32.2),
    (None, 0.10, -26.4),
    # another fraction: the lines move and drop.  The strongest is k = 27
    # at 1 MHz; the 16-harmonic first version called it -56.5 (k = 8)
    (10.037e9, 0.05, -55.8),
])
def test_sawtooth_spurs_match_simulate(fout, ge, worst_dbc):
    errs, pred = _line_errors(_pll(ge, fout))
    assert max(pred.values()) == pytest.approx(worst_dbc, abs=0.15)
    # six strongest lines each; measured 0.37 dB worst over these four
    assert max(abs(e) for e in errs) < 0.6, errs


def test_the_stock_line_is_where_the_audit_found_it():
    pred = _predicted(_pll(0.05).analyze())
    assert max(pred, key=pred.get) == pytest.approx(600e3, abs=1.0)


def test_gain_error_and_inl_add_coherently():
    """One error function of the swept phase, one Fourier series: the INL
    and the sawtooth are summed before the transform, not as powers."""
    inl = (1e-12, 1.0, 0.0)
    errs, both = _line_errors(_pll(0.02, inl=inl))
    assert max(abs(e) for e in errs) < 0.5, errs
    # and the sum is not either one alone
    alone_ge = max(_predicted(_pll(0.02).analyze()).values())
    alone_inl = max(_predicted(_pll(0.0, inl=inl).analyze()).values())
    assert abs(max(both.values()) - alone_ge) > 0.5
    assert abs(max(both.values()) - alone_inl) > 0.5


def test_period_calibration_removes_the_spur():
    """The note says simulate(tdc_cal=...) removes it; that is a claim."""
    pll = _pll(0.05)
    cpp_nom = (1.0 / pll.cfg.fout) / pll.cfg.tdc.t_res
    raw = _lines_dbc(pll.simulate(400_000, seed=1), pll.cfg.fref, [600e3])
    cal = _lines_dbc(pll.simulate(400_000, seed=1,
                                  tdc_cal=TdcPeriodCal(cpp_nom)),
                     pll.cfg.fref, [600e3])
    assert raw[600e3] == pytest.approx(-32.3, abs=0.3)
    assert cal[600e3] < raw[600e3] - 20.0, (raw, cal)


def _line_jitter_fs(pll, ar):
    lo, hi = pll.cfg.int_band
    var = sum((2 * 10 ** (v / 20)) ** 2 / 2
              for f, v in _predicted(ar).items() if lo <= f <= hi)
    return np.sqrt(var) / (2 * np.pi * pll.cfg.fout) * 1e15


def _note_line_fs(ar):
    note = next(n for n in ar.notes if "taken as uncalibrated" in n)
    return float(re.search(r"The lines are ([\d.]+) fs", note).group(1))


def _lte20(ge):
    """polar_tx's LTE-20 loop (polartx.presets.lte20_adpll, 2026-11): fref
    122.88 MHz, 1.95 GHz, 1 MHz loop, 1 ps TDC.  frac = 0.8691, so the
    sawtooth's low harmonics fold to 16, 32, 48 MHz -- outside the loop --
    and the strongest in-band line is the 23rd, at 1.2 MHz."""
    fref, fout = 122.88e6, 1.95e9
    alpha, rho = design_adpll_dlf(fref, 1e6, 60.0)
    osc = OscConfig(f0=fout, gain=60e3, pn_dbchz=-121.0, pn_foffset=1e6,
                    pn_f1f3=300e3, pn_floor_dbchz=-155.0)
    return ADPLL(ADPLLConfig(
        fref=fref, fout=fout, osc=osc, dlf=DLFConfig(alpha=alpha, rho=rho),
        mode="tdc", tdc=TDCConfig(t_res=1e-12, n_bits=10, gain_error=ge),
        int_band=(1e3, fref / 2)))


def test_a_high_harmonic_that_folds_in_band_is_in_the_table():
    """Found the day after the sawtooth shipped, measuring it on polar_tx's
    loops before asking them to take it: the series stopped at 16 harmonics
    (enough for an INL sine), the 23rd is this loop's second-strongest line,
    and noise + lines summed to 423.6 fs against 489.7 simulated.  The stock
    channel had hidden it -- its low harmonics are the in-band ones."""
    pll = _lte20(0.05)
    ar = pll.analyze()
    pred = _predicted(ar)
    sim = pll.simulate(400_000, seed=1)
    k23 = next((f for f in pred if abs(f - 1.2e6) < 1.0), None)
    assert k23 is not None, sorted(pred)
    top = sorted(pred, key=lambda f: -pred[f])[:5]
    assert k23 in top[:2]
    meas = _lines_dbc(sim, pll.cfg.fref, top)
    # measured: -55.7 dBc at 1.2 MHz against -55.2 predicted; the worst of
    # the five is 1.4 dB (5.76 MHz).  Weaker lines read lower than predicted
    # on this loop, 2 dB at -64 dBc and 8 dB at -68: the model errs high
    # there and does not say why (cairn/cross-domain.md, open)
    assert meas[k23] == pytest.approx(pred[k23], abs=0.8)
    assert max(abs(meas[f] - pred[f]) for f in top) < 1.7
    assert sim.jitter_fs == pytest.approx(489.7, rel=0.01)
    both = np.hypot(ar.jitter_fs, _note_line_fs(ar))
    assert both == pytest.approx(sim.jitter_fs, rel=0.03)    # measured 1.2 %
    # 93 lines within 40 dB; a person is shown 16 and told so, and the
    # note's figure is over all 93: 449.9 fs, where the 16 listed are 439.3
    assert len(pred) == 16
    assert _note_line_fs(ar) == pytest.approx(449.9, abs=0.5)
    assert _line_jitter_fs(pll, ar) == pytest.approx(439.3, abs=0.5)
    assert "the 16 strongest are listed" in next(
        n for n in ar.notes if "taken as uncalibrated" in n)


def test_the_sawtooth_series_is_the_analytic_one_to_the_last_harmonic():
    """One-sided amplitude of harmonic k of a sawtooth ge periods deep is
    ge*Tosc/(pi*k).  Taken off a sampled ramp, so the grid has to be fine
    enough for the last harmonic kept: 0.06 dB at k = 1024 on 16384 points,
    0.9 dB on the 4096 the INL uses."""
    from pllsim.core import tdcspurs
    tdc = TDCConfig(t_res=1e-12, n_bits=10, gain_error=0.05)
    fout, fref, frac = 1.95e9, 100e6, 0.50307     # no two harmonics collide
    tab = tdcspurs.tdc_inl_spur_table(tdc, frac, fref, fout, f_min=0.0,
                                      dyn_db=0)
    k = np.arange(1, tdcspurs.N_HARM_SAWTOOTH + 1)
    nu = (k * frac) % 1.0
    offs = np.round(np.minimum(nu, 1.0 - nu) * fref, 3)
    assert len(set(offs)) == k.size == len(tab) == 1024
    exact = 20 * np.log10(2 * np.pi * fout * (0.05 / fout) / (np.pi * k) / 2)
    err = np.array([tab[f] for f in offs]) - exact
    assert np.max(np.abs(err)) < 0.1, (err[0], err[-1])


def test_an_inl_alone_still_takes_sixteen_harmonics():
    """The long series is for the sawtooth.  An INL sine keeps the 16-
    harmonic, 4096-point transform it always had, so no INL figure moves."""
    from pllsim.core import tdcspurs
    pll = _pll(0.0, inl=(1e-12, 1.0, 0.0))
    c = pll.cfg
    assert tdcspurs.tdc_inl_spur_table(c.tdc, c.fcw % 1.0, c.fref, c.fout) == \
        tdcspurs.tdc_inl_spur_table(c.tdc, c.fcw % 1.0, c.fref, c.fout,
                                    n_harm=16)
    a = tdcspurs.inl_fourier_coeffs(c.tdc.inl_sin, 1.0, 16)
    assert a.size == 16 and np.count_nonzero(a > 1e-6 * a.max()) == 1


@pytest.mark.parametrize("ge, sim_fs", [(0.05, 601.7), (-0.10, 1234.9)])
def test_noise_plus_lines_is_the_simulated_jitter(ge, sim_fs):
    """The audit's headline was jitter: analyze 118 fs, simulate 602 fs.
    analyze()'s jitter_fs is noise only, by the library's convention, so it
    still reads 125 -- and the spur table is the other 590.  Together they
    must be what simulate() integrates, or the table is decoration."""
    pll = _pll(ge)
    ar = pll.analyze()
    sim = pll.simulate(400_000, seed=1)
    assert sim.jitter_fs == pytest.approx(sim_fs, rel=0.01)
    lines = _note_line_fs(ar)
    both = np.hypot(ar.jitter_fs, lines)
    assert both == pytest.approx(sim.jitter_fs, rel=0.02)   # measured 0.2 %
    # the note's figure is summed over the whole family, the table lists the
    # 16 strongest: here they are all but 0.1 fs of it
    listed = _line_jitter_fs(pll, ar)
    assert listed <= lines + 0.05 and listed == pytest.approx(lines, rel=1e-3)


# ------------------------------------------------------------------- noise

@pytest.mark.parametrize("ge, ref_dbchz", [
    (0.05, None), (-0.10, None), (-0.10, -175.0)])
def test_wrap_noise_between_the_lines(ge, ref_dbchz):
    """Two budgets on purpose.  The term is first order and good to about
    a factor of 1.5: on the stock budget the total reads 0.4-0.7 dB low at
    -0.10, with a quiet reference 0.1-0.6 dB high.  One budget alone would
    let the level drift by 2x in the direction it happens to err."""
    pll = _pll(ge)
    if ref_dbchz is not None:
        pll.cfg.ref_pn_dbchz = ref_dbchz
    ar = pll.analyze(F_BETWEEN)
    total = ar.pn_breakdown["total"]
    wrap = ar.pn_breakdown["tdc_gain_wrap"]
    sim = _between_lines(pll)
    err = 10 * np.log10(sim / total)
    assert np.max(np.abs(err)) < 1.0, err
    if ge == -0.10:
        # a quarter of the budget.  Means over the five offsets, so one
        # band's estimation scatter (0.2 dB) does not decide it
        without = np.mean(10 * np.log10(sim / (total - wrap)))
        doubled = np.mean(10 * np.log10(sim / (total + wrap)))
        if ref_dbchz is None:
            assert without > 1.5, without       # measured 2.0 low without it
        else:
            assert doubled < -1.2, doubled      # measured 1.6 high at twice


def test_noise_sees_unit_gain():
    """The gain error does not scale the loop: for noise the period wraps
    restore the detector's gain to 1.  Scaling it by 1/(1+ge) left 1-12 dB
    of broadband excess unexplained (measured, then reverted)."""
    a, b = _pll(0.0).analyze(), _pll(0.1).analyze()
    assert b.loop.f_ugb == a.loop.f_ugb
    assert b.loop.pm_deg == a.loop.pm_deg
    for name in ("ref", "dco", "tdc_quant"):
        key = next(k for k in a.pn_breakdown if k.startswith(name))
        assert np.array_equal(a.pn_breakdown[key], b.pn_breakdown[key]), key


def test_zero_gain_error_adds_nothing():
    ar = _pll(0.0).analyze()
    assert "tdc_gain_wrap" not in ar.pn_breakdown
    assert not _predicted(ar)
    assert any("ideal TDC" in n for n in ar.notes)
    assert not any("gain error" in n for n in ar.notes)


# ------------------------------------------------- where the model stops

def test_notes_say_which_regime():
    inside = _pll(0.05).analyze().notes
    assert any("taken as uncalibrated" in n for n in inside)
    assert not any("first order" in n or "not modelled" in n for n in inside)
    assert not any("ideal TDC" in n for n in inside)

    beyond = _pll(0.2).analyze().notes
    assert any("first order" in n for n in beyond)

    p = _pll(0.05)
    p.cfg.fout = round(p.cfg.fout / p.cfg.fref) * p.cfg.fref
    ar = p.analyze()
    assert any("not modelled" in n for n in ar.notes)
    # and it does not pretend: no term, no spur on the integer channel
    assert "tdc_gain_wrap" not in ar.pn_breakdown
    assert not _predicted(ar)


def test_beyond_model_predicate():
    f = boundaries.tdc_gain_error_beyond_model
    lim = boundaries.TDC_GAIN_ERROR_LINEAR
    assert not f(100.503, 0.0) and not f(100.0, 0.0)
    assert not f(100.503, lim) and not f(100.503, -lim)
    assert f(100.503, lim * 1.01) and f(100.503, -lim * 1.01)
    assert f(100.0, 0.01) and f(100.0, -0.01)


def test_boundary_fires_only_with_a_gain_error():
    entry = next(b for b in BOUNDARIES if b.code == "tdc-gain-error")

    def ctx(pll):
        return BoundaryContext(pll=pll, ar=None, sim=None, band=(1e5, 1e6),
                               n_cycles=1)
    assert entry.applies(ctx(_pll(0.05)))
    assert entry.applies(ctx(_pll(-0.01)))
    assert not entry.applies(ctx(_pll(0.0)))
    # the BBPD loop has a TDCConfig too and never uses it
    assert not entry.applies(ctx(presets.ALL_PRESETS["adpll_bb_100m_10p05g"]()))
