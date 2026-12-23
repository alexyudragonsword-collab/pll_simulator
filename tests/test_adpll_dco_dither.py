"""The DCO word's quantization is white only while the word moves.

``analyze()`` budgets the quantization of the DCO's tuning word as white
noise (``dco_quant``).  On polar_tx's LTE-20 loop, unmodulated, the engine's
record sat 1.4-2.2 dB under that budget above 0.2 fref, where dco_quant is
most of it: the word moves 0.09 LSB RMS there, and a first-order dither fed
a word that hardly moves is a sawtooth, not noise.  Found 2026-12-23 while
measuring a re-vendor request; the formula before issue #94 carried the same
assumption and fitted that loop by coincidence.

What is here:

* the two figures the flag is computed from, against the engine -- the
  word's movement, and the dither's error itself, both recorded from the
  kernel (see ``_kernel_record``);
* that the *structure* of the term is right: with the measured colour in
  place of "white", the record meets the model;
* the predicate, the note and the registered boundary.

Not fixed: ``analyze()`` flags the case, it does not predict the colour.
"""
from __future__ import annotations

import inspect
from dataclasses import replace

import numpy as np
import pytest
from scipy.signal import welch

import pllsim.arch.adpll as adpll_mod
from pllsim import presets
from pllsim.arch.adpll import ADPLL
from pllsim.core.boundaries import (
    DCO_QUANT_SHARE,
    DCO_WORD_LSB,
    DCO_WORD_LSB_ROUNDED,
    dco_quant_not_white,
)
from pllsim.validation import BOUNDARIES, CROSS_DOMAIN_GAPS, compare_domains

N = 120_000
RECORDED = "otw_rec[n] = otw_q"


def _stock(k: float = 1.0, **kw) -> ADPLL:
    c = presets.adpll_100m_10p05g().cfg
    return ADPLL(replace(c, osc=replace(c.osc, gain=c.osc.gain * k), **kw))


def _kernel_record(pll: ADPLL, what: str, monkeypatch, seed: int = 1):
    """Run the TDC kernel with ``what`` in the place of the quantized word.

    The engine records the word after quantization; neither the word before
    it nor the dither's error is in any result.  So the kernel's own source
    is run with one line changed -- the line that fills the record -- and
    nothing else: same arithmetic, same draws.  Interpreted, whatever
    PLLSIM_JIT says, because a compiled function cannot be cached from a
    string.  If the kernel is rewritten so that the line is gone, this
    fails here, loudly, rather than measuring something else.
    """
    fn = getattr(adpll_mod.adpll_tdc_kernel, "py_func", adpll_mod.adpll_tdc_kernel)
    src = inspect.getsource(fn)
    assert src.count(RECORDED) == 1, "the kernel no longer records the word this way"
    ns = dict(vars(adpll_mod))
    ns["kernel"] = lambda f: f
    exec(src.replace(RECORDED, f"otw_rec[n] = {what}"), ns)
    monkeypatch.setattr(adpll_mod, "adpll_tdc_kernel", ns["adpll_tdc_kernel"])
    sim = pll.simulate(N, seed=seed)
    monkeypatch.undo()
    return sim, np.asarray(sim.ctrl)[N // 4:]


BANDS = ((0.03, 0.1), (0.1, 0.2), (0.2, 0.3), (0.3, 0.4), (0.4, 0.495))


def _by_band(f, s, fs):
    return np.array([np.mean(s[(f >= a * fs) & (f < b * fs)]) for a, b in BANDS])


def _colour(q, fs):
    """PSD of the dither's error over that of white 1/12 LSB^2, per band."""
    f, pxx = welch(q - q.mean(), fs=fs, nperseg=2048)
    return _by_band(f, pxx, fs) * 6.0 * fs


# ------------------------------------------------------------ the two figures

@pytest.mark.parametrize("k, want", [(1.0, 0.599), (4.0, 0.150), (8.0, 0.075)])
def test_word_movement_is_the_engines(k, want, monkeypatch):
    pll = _stock(k)
    assert pll.dco_word_rms_lsb() == pytest.approx(want, abs=0.002)
    _sim, word = _kernel_record(pll, "otw", monkeypatch)
    assert float(np.std(word)) == pytest.approx(pll.dco_word_rms_lsb(), rel=0.06)


def test_word_movement_scales_with_the_step_and_nothing_else():
    """The loop is normalized to the step, so only the unit changes."""
    assert _stock(4.0).dco_word_rms_lsb() == pytest.approx(
        _stock().dco_word_rms_lsb() / 4.0, rel=1e-9)


def test_share_is_of_the_reference_rate_budget_above_a_tenth_of_fref():
    pll = _stock(4.0)
    c = pll.cfg
    f = np.geomspace(c.fref / 10.0, c.fref / 2.0, 60)
    ps = pll.analyze(f).pn_sampled
    assert pll.dco_quant_share() == pytest.approx(
        float(np.max(ps["dco_quant"] / ps["total"])), rel=1e-12)
    assert pll.dco_quant_share() == pytest.approx(0.736, abs=0.003)
    assert _stock().dco_quant_share() == pytest.approx(0.149, abs=0.003)


@pytest.mark.parametrize("k, order", [(1.0, 1), (1.0, 0), (4.0, 0)])
def test_the_share_is_largest_above_a_tenth_of_fref(k, order):
    """Why the window starts there and why moving its lower edge changes
    nothing (a mutation that starts it at 1 kHz stays green, and should):
    the loop takes the word's quantization out in band, so what is left of
    it is largest far out."""
    pll = _stock(k, dco_dither_order=order)
    f = np.geomspace(1e3, pll.cfg.fref / 2.0, 400)
    ps = pll.analyze(f).pn_sampled
    part = ps["dco_quant"] / ps["total"]
    assert f[np.argmax(part)] > 0.2 * pll.cfg.fref
    assert pll.dco_quant_share() == pytest.approx(float(np.max(part)), rel=2e-3)


# ------------------------------------------------- the assumption, measured

def test_a_moving_word_dithers_white_and_a_still_one_does_not(monkeypatch):
    busy, still = _stock(), _stock(16.0)            # 0.60 and 0.04 LSB
    _s, q = _kernel_record(busy, "qerr", monkeypatch)
    white = 10 * np.log10(_colour(q, busy.cfg.fref))
    assert np.max(np.abs(white)) < 0.5, white        # measured within 0.2
    assert np.var(q) * 12.0 == pytest.approx(1.0, abs=0.03)
    _s, q = _kernel_record(still, "qerr", monkeypatch)
    off = 10 * np.log10(_colour(q, still.cfg.fref))
    assert np.max(np.abs(off)) > 2.0, off            # measured 3-6


def test_the_term_is_right_once_its_colour_is(monkeypatch):
    """16x the step: dco_quant is 98 % of the budget and the record is
    2.5-3.5 dB off the model in the upper bands.  Put the dither's measured
    spectrum where the model says "white" and it is not."""
    pll = _stock(16.0)
    fs = pll.cfg.fref
    sim, q = _kernel_record(pll, "qerr", monkeypatch)
    colour = _colour(q, fs)
    fg = np.geomspace(0.02 * fs, 0.5 * fs, 3000)
    ps = pll.analyze(fg).pn_sampled
    record = _by_band(sim.f_psd, sim.s_phi_psd, fs)
    as_white = 10 * np.log10(record / _by_band(fg, ps["total"], fs))
    quant = _by_band(fg, ps["dco_quant"], fs)
    coloured = 10 * np.log10(
        record / (_by_band(fg, ps["total"], fs) + quant * (colour - 1.0)))
    assert np.max(np.abs(as_white)) > 2.0, as_white
    # measured: 0.1 dB in the four bands from 0.1 fref up, and 0.8 dB in
    # 0.03-0.1 fref, which this does not explain to the same accuracy
    assert np.max(np.abs(coloured[1:])) < 0.3, coloured
    assert abs(coloured[0]) < 1.0, coloured
    assert np.max(np.abs(as_white[1:])) > 5 * np.max(np.abs(coloured[1:]))


# ------------------------------------------------------------- the predicate

@pytest.mark.parametrize("mode, order, word, share, want", [
    ("tdc", 1, 0.29, 0.5, True),
    ("tdc", 1, 0.31, 0.5, False),             # the word moves enough
    ("tdc", 1, 0.05, 0.19, False),            # too little of the budget
    ("tdc", 1, 0.05, 0.21, True),
    ("tdc", 0, 0.9, 0.5, True),               # rounding needs a full LSB
    ("tdc", 0, 1.1, 0.5, False),
    ("tdc", 2, 0.29, 0.5, True),
    ("dtc_bbpd", 1, 5.0, 0.21, True),         # no spread makes it white
    ("dtc_bbpd", 1, 5.0, 0.19, False),
])
def test_predicate(mode, order, word, share, want):
    assert dco_quant_not_white(mode, order, word, share) is want
    assert (DCO_WORD_LSB, DCO_WORD_LSB_ROUNDED, DCO_QUANT_SHARE) == (0.3, 1.0, 0.2)


# ------------------------------------------------------- the note, the flag

def _told(pll) -> list[str]:
    return [n for n in pll.analyze().notes if n.startswith("dco_quant assumes")]


def test_analyze_says_so_with_the_two_figures():
    (note,) = _told(_stock(4.0))
    assert "moves 0.15 LSB RMS, under 0.3" in note
    assert "74 % of the budget above fref/10" in note
    assert "repeats instead of randomizing" in note
    assert "simulate()" in note


def test_rounding_and_bang_bang_are_told_apart():
    (note,) = _told(_stock(4.0, dco_dither_order=0))
    assert "moves 0.15 LSB RMS, under 1:" in note and "the loop hunts" in note
    assert "42 % of the budget" in note
    bb = presets.ALL_PRESETS["bench_dartizio23_adpllbb_500m_9p2515g"]().cfg
    bb = ADPLL(replace(bb, osc=replace(bb.osc, gain=bb.osc.gain * 4.0)))
    assert bb.dco_quant_share() > 0.4
    (note,) = _told(bb)
    assert "bang-bang loop's DCO word takes few values" in note
    assert "LSB RMS" not in note


@pytest.mark.parametrize("name", [n for n, p in presets.ALL_PRESETS.items()
                                  if isinstance(p(), ADPLL)])
def test_no_stock_loop_is_flagged(name):
    """Three presets, and the reason each is clear: the TDC loop moves its
    word 0.60 LSB; the two bang-bang ones keep dco_quant at 5 and 10 %."""
    pll = presets.ALL_PRESETS[name]()
    assert not _told(pll)
    c = pll.cfg
    assert not dco_quant_not_white(c.mode, c.dco_dither_order,
                                   pll.dco_word_rms_lsb(), pll.dco_quant_share())


def test_the_boundary_is_registered_and_fires_in_the_comparison():
    entry = next(b for b in BOUNDARIES if b.code == "dco-dither-white")
    assert "0.3 LSB" in entry.statement and entry.extra_db == 0.0
    got = compare_domains(_stock(4.0), n_cycles=N, seed=1)
    assert "dco-dither-white" in got.flags
    assert got.worst_db < 1.5                         # measured 0.4-0.9
    assert "dco-dither-white" not in compare_domains(
        _stock(), n_cycles=N, seed=1).flags
    # other architectures have no DCO word; the predicate must not ask
    cp = presets.ALL_PRESETS["cppll_19p2m_4p8g"]()
    assert "dco-dither-white" not in compare_domains(cp, n_cycles=30_000, seed=1).flags
    assert any(g.code == "dco-dither-white" for g in CROSS_DOMAIN_GAPS)
