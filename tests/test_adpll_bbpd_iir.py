"""The bang-bang loop filter's IIR stages act in the time domain too.

Dial-audit finding ``IIR``: ``dlf.iir_lambdas`` reached ``analyze()`` in both
ADPLL modes and ``simulate()`` only in the TDC one.  ``adpll_bbpd_kernel``
took alpha and rho and no IIR state, so a bang-bang loop designed with an IIR
pole read 14.6 degrees of margin in the linear model and ran as the stock
loop in the time domain: 140.69 fs for ``()``, ``(0.1,)`` and ``(0.02,)``
alike, bit for bit.

The stages now sit where ``_dlf_fr()`` has always written them and where the
TDC kernel has them: after the PI sum, before the centre word.  The same
three places carry them -- the kernel, the export's golden engine, and the
RNM top that is a transplant of it.
"""
import warnings

import numpy as np
import pytest
from scipy.signal import welch

from pllsim.core.jitter import rms_jitter_fs
from pllsim.export import export
from pllsim.export import rnm_golden as rg
from pllsim.guiutil import make_pll

PRESET = "adpll_bb_100m_10p05g"


def _pll(lam: str):
    return make_pll(PRESET, {"dlf.iir_lambdas": lam})


def _sim(lam: str, n: int = 200_000):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _pll(lam).simulate(n, seed=1)


# measured at 200k cycles, seed 1: simulate()'s jitter over the model's
# reading of that record (pn_sampled), both over the record's band [fs]
#   ()       140.69 / 108.62     (0.5,)   140.41 / 109.24
#   (0.1,)   156.35 / 126.51     (0.02,)  281.83 / 242.04
@pytest.mark.parametrize("lam,sim_fs,over", [
    ("(0.5,)", 140.41, 1.285), ("(0.1,)", 156.35, 1.236), ("(0.02,)", 281.83, 1.164)])
def test_the_time_domain_follows_the_iir(lam, sim_fs, over):
    """Both domains move with the stage, and the gap between them is pinned.

    The record reads 16-29 % over the model here.  On the stock loop
    (29.5 %) that splits in two, both measured: the loop's own steady-state
    gap (bbpd-linearization, the record ~3 dB over the model inside the
    bandwidth: 123-125 fs against 108.6 from 400k cycles up, +14 %) and a
    settling transient still inside the first half of a 200k-cycle record
    (140.7 fs from its last three quarters, 124.4 from its last half).  The
    split was not measured for the three loops below.

    Until 2026-12 this asserted 15 % against analyze().jitter_fs and passed,
    because that figure integrated a copy of its own plateau at fref
    (issue #94): 141.83 fs on the stock loop, of which 108.6 is below
    45 MHz.  Two errors of opposite sign, not an agreement.
    """
    p = _pll(lam)
    a = p.analyze()
    s = _sim(lam)
    assert s.jitter_fs == pytest.approx(sim_fs, rel=0.02)
    _src, f_s, _s, fs = s.reported_psd()
    model = rms_jitter_fs(a.f, a.pn_sampled["total"], p.cfg.fout,
                          max(p.cfg.int_band[0], f_s[0]), 0.45 * fs)
    assert s.jitter_fs / model == pytest.approx(over, abs=0.03)
    # the output's own figure is a different integral and close to it here
    assert a.jitter_fs == pytest.approx(model, rel=0.01)


def test_a_slow_stage_no_longer_runs_as_the_stock_loop():
    stock = _sim("()")
    slow = _sim("(0.02,)")
    assert stock.jitter_fs == pytest.approx(140.69, rel=0.01)
    # this was 1.000000 exactly: the phase records were identical
    assert slow.jitter_fs / stock.jitter_fs == pytest.approx(2.00, rel=0.05)
    assert not np.array_equal(stock.phase_err_out, slow.phase_err_out)


def _peak(lam: str, n: int = 400_000):
    """(peak frequency, peak height over the 100 kHz level [dB]) of the
    simulated phase PSD and of analyze()'s total, in thirty log bins from
    100 kHz to 20 MHz."""
    p = _pll(lam)
    a = p.analyze()
    x = np.asarray(_sim(lam, n).phase_err_out)[n // 4:]
    f, pxx = welch(x - x.mean(), fs=p.cfg.fref, nperseg=8192, window="hann")
    f, pxx = f[1:], pxx[1:]
    model = np.interp(f, np.asarray(a.f), np.asarray(a.pn_breakdown["total"]))
    edges = np.geomspace(1e5, 2e7, 31)
    out = []
    for spec in (pxx, model):
        lvl = np.array([spec[(f >= lo) & (f < hi)].mean()
                        for lo, hi in zip(edges[:-1], edges[1:], strict=True)])
        i = int(lvl.argmax())
        out.append((float(np.sqrt(edges[i] * edges[i + 1])),
                    float(10 * np.log10(lvl[i] / lvl[0]))))
    return out


def test_the_loop_peaks_where_the_model_puts_the_peak():
    """A 0.02 stage takes the margin to 14.6 degrees and analyze() reads
    11.9 dB of peaking near 700 kHz.  The time domain now has that peak:
    639 kHz and +11.7 dB over the 100 kHz level, against 762 kHz and +13.5 dB.
    The stock loop has none (under 1 dB in either domain).

    The model's peak sits 19 % above the simulated one.  That is the
    bang-bang linearization, not the stage: with no IIR and the margin
    lowered by rho alone it is 19-42 % above (rho 0.25, 0.5, 1.0).
    cairn/cross-domain.md."""
    (fs_sim, h_sim), (fs_mod, h_mod) = _peak("(0.02,)")
    assert h_mod > 10.0 and h_sim > 10.0, (h_sim, h_mod)
    assert 0.5e6 < fs_sim < 0.9e6, fs_sim
    assert fs_sim == pytest.approx(fs_mod, rel=0.30), (fs_sim, fs_mod)
    (_, h0_sim), (_, h0_mod) = _peak("()")
    assert h0_sim < 2.0 and h0_mod < 2.0, (h0_sim, h0_mod)


@pytest.mark.parametrize("lam", ["()", "(0.5,)", "(0.1,)", "(0.5, 0.25)"])
def test_the_golden_engine_and_the_kernel_agree_cycle_for_cycle(lam):
    """export's golden engine is a second, pure-Python writing of the loop;
    noise and calibration off, the two must give the same DCO word and the
    same frequency on every cycle.  They did for the stock loop and for no
    other: the golden engine had no IIR either."""
    p = _pll(lam)
    n = 20_000
    g = rg.golden_adpll_bbpd(p.cfg, n)
    s = p.simulate(n, noise=False, calibration=False)
    assert np.array_equal(g["otw_q"], np.asarray(s.ctrl))
    assert np.array_equal(g["fv"], np.asarray(s.freq_out))


def _rnm_top(lam: str, tmp_path) -> str:
    export(_pll(lam), tmp_path, name="x", n_golden=64, n_vectors=64)
    return (tmp_path / "x" / "rnm" / "x_top_rnm.vams").read_text()


def test_the_rnm_top_carries_the_stages(tmp_path):
    """The RNM top is a transplant of the golden engine and is checked
    against its table cycle by cycle in the simulator, so it has to carry
    the same filter.  Text only: no Verilog simulator here compiles .vams."""
    top = _rnm_top("(0.5, 0.25)", tmp_path)
    lines = [ln.strip() for ln in top.splitlines()]
    i = lines.index("acc = acc + RHO*e;")
    assert lines[i + 1:i + 5] == [
        "x = ALPHA*e + acc;",
        "iir0 = iir0 + LAM0*(x - iir0);",
        "iir1 = iir1 + LAM1*(iir0 - iir1);",
        "otw = iir1 + OTW_CENTER;"]
    assert "parameter real LAM0 = 0.5," in top
    assert "parameter real LAM1 = 0.25," in top
    for decl in ("real iir0;", "real iir1;", "real x;",
                 "iir0 = 0.0;", "iir1 = 0.0;"):
        assert decl in lines, decl


def test_without_a_stage_the_rnm_top_is_the_text_it_was(tmp_path):
    top = _rnm_top("()", tmp_path)
    lines = [ln.strip() for ln in top.splitlines()]
    i = lines.index("acc = acc + RHO*e;")
    assert lines[i + 1] == "otw = ALPHA*e + acc + OTW_CENTER;"
    assert "LAM" not in top and "iir" not in top and "real x;" not in lines
