"""A reference doubler's duty error, in the linear model (dial audit, DBL).

``ref_doubler_duty_err`` acted in simulate() only: the line at fref/2 is the
whole point of the field and analyze()'s spur table did not contain it.  It
does now, and so does the second thing the time domain showed -- the jitter
rises with the duty error, because the PFD is left a standing error and the
charge pump stays on for it.

What is checked here against the time domain, and what is not:

* the line, against an *oversampled* run (the reference-rate record cannot
  resolve fref/2: it is that record's Nyquist frequency);
* the jitter ratio, against the reference-rate run over the common band;
* the reader itself at half the record rate, which read 3.01 dB high;
* fractional-N is NOT modelled (residue folding) -- the note and the
  boundary are pinned instead, and the gap in tests/test_cross_domain_sweep.
"""
import numpy as np
import pytest

from pllsim.core.jitter import rms_jitter_fs
from pllsim.core.spectrum import HALF_RATE_PHRASE, find_spurs, periodogram_psd
from pllsim.guiutil import make_pll
from pllsim.validation import BOUNDARIES, BoundaryContext

STOCK = "cppll_19p2m_4p8g"


def _pll(name, err):
    return make_pll(name, {"ref_doubler_duty_err": repr(err)})


def _key(pll):
    return f"doubler_spur@{pll.cfg.fref / 2:.0f}Hz"


# ------------------------------------------------------------------ line
@pytest.mark.fine_heavy
@pytest.mark.parametrize("name,err,expect", [
    (STOCK, 2e-4, -44.95),
    (STOCK, 2e-3, -24.95),
    (STOCK, 2e-2, -4.95),
    ("cppll_frac_38p4m_6g", 5e-3, -26.78),
    ("bench_dadalt03_cppll_311m_2p488g", 5e-3, -97.69),
])
def test_line_matches_the_oversampled_run(name, err, expect):
    """Measured 0.07 dB apart at most; h_lp at fref/2 alone is 6 dB low and
    one image short of that is 0.3 dB off, so 0.2 dB separates them."""
    pll = _pll(name, err)
    got = pll.analyze().spurs_analytic[_key(pll)]
    assert got == pytest.approx(expect, abs=0.02)
    sim = pll.simulate(40_000, seed=1, noise=False, fine_oversample=16)
    assert sim.spurs_fft[pll.cfg.fref / 2] == pytest.approx(got, abs=0.2)


def test_line_is_absent_without_a_duty_error():
    ar = make_pll(STOCK).analyze()
    assert not [k for k in ar.spurs_analytic if k.startswith("doubler")]
    assert "cp_doubler" not in ar.pn_breakdown
    assert not [n for n in ar.notes if "doubler" in n]


def test_line_follows_the_sign_and_scales_with_the_error():
    a = _pll(STOCK, 1e-3).analyze().spurs_analytic
    b = _pll(STOCK, -1e-2).analyze().spurs_analytic
    k = "doubler_spur@9600000Hz"
    assert b[k] - a[k] == pytest.approx(20.0, abs=1e-6)


def test_line_key_carries_its_offset_for_the_clock_profile():
    """export.clock_profile reads the offset out of the key; a bare
    ``doubler_spur`` would raise there, as ``ref_spur`` without fref does."""
    from pllsim.export.clock_profile import spur_entries
    pll = _pll(STOCK, 2e-3)
    rows = dict(spur_entries(pll.analyze(), fref=pll.cfg.fref))
    assert rows[pll.cfg.fref / 2] == pytest.approx(-24.95, abs=0.02)


# ------------------------------------------------------------- on-time noise
def test_jitter_rise_matches_the_run():
    """2 % duty error: the PFD stands +/-1.08 ns off, the pump is on 6.4x
    longer, its thermal part 6.4x larger.  Ratio to the error-free loop over
    the band both domains cover: 1.1395 here, 1.1406 measured (200k cycles,
    seed 1).  Without the term the model's ratio is 1.0000."""
    def model(err):
        pll = _pll(STOCK, err)
        ar = pll.analyze()
        c = pll.cfg
        return rms_jitter_fs(ar.f, ar.pn_breakdown["total"], c.fout,
                             c.int_band[0], 0.45 * c.fref)

    def run(err):
        return _pll(STOCK, err).simulate(200_000, seed=1).jitter_fs

    r_model = model(0.02) / model(0.0)
    r_sim = run(0.02) / run(0.0)
    assert r_model == pytest.approx(1.1395, abs=2e-3)
    assert r_sim == pytest.approx(r_model, rel=0.01)


def test_on_time_term_is_thermal_only():
    """The 1/f sequence is injected per cycle whatever the on-time
    (ChargePump.prime_flicker), so the added path has no flicker corner: at
    1 kHz, a decade and more under the pump's 100 kHz corner, it sits that
    corner below the pump's own noise scaled by the on-time ratio."""
    pll = _pll(STOCK, 0.02)
    ar = pll.analyze()
    c = pll.cfg
    i = int(np.argmin(np.abs(ar.f - 1e3)))
    dt = float(next(n for n in ar.notes if "standing" in n)
               .split("standing +/-")[1].split(" ps")[0]) * 1e-12
    ratio = ar.pn_breakdown["cp_doubler"][i] / ar.pn_breakdown["cp"][i]
    want = (dt / c.cp.t_reset) / (1.0 + c.cp.flicker_corner / ar.f[i])
    assert ratio == pytest.approx(want, rel=1e-2)      # dt is read from a 3-digit note


# ------------------------------------------------ the reader at half the rate
def test_reader_at_half_the_record_rate():
    """A*(-1)^n holds both sidebands in one bin: A^2, not A^2/2.  The reader
    halved it like any other bin and read 3.01 dB high."""
    fs, a = 19.2e6, 1e-2
    x = a * np.where(np.arange(1 << 14) % 2 == 0, 1.0, -1.0)
    f, s = periodogram_psd(x, fs)
    assert f[-1] == fs / 2
    right = find_spurs(f, s, [fs / 2], fs=fs)[fs / 2]
    assert right == pytest.approx(20 * np.log10(a / 2), abs=0.02)
    assert find_spurs(f, s, [fs / 2])[fs / 2] - right == pytest.approx(3.0103, abs=1e-3)
    # an ordinary bin is untouched by fs
    t = np.arange(1 << 14) / fs
    fo = 4096 * fs / (1 << 14)
    f, s = periodogram_psd(a * np.sin(2 * np.pi * fo * t), fs)
    assert find_spurs(f, s, [fo], fs=fs)[fo] == find_spurs(f, s, [fo])[fo]


@pytest.mark.fine_heavy
def test_reference_rate_reading_on_the_stock_loop():
    """A record taken once per edge holds the phase AT the edges, and at
    fref/2 that is the sampled loop's response at z = -1: the edges
    alternate by a L/(1+L) -- the duty error less what the PFD is left with
    -- which is not the line, 2 |G(fref/2)| a/(1+L).  -23.81 dBc from that
    expression and -23.83 from the run, against a line of -24.95 that the
    oversampled record reads to 0.01 dB.  (The 0.02 dB is the error pulse's
    width, which a linear expression does not have: it goes as the duty
    error -- tests/test_ref_rate_step.py.  While the reference-rate engine
    took the charge as an impulse the two agreed to 0.004 dB, being the
    same picture.)

    (While the engine held the control voltage through each period the
    reference-rate bin read -25.02 here, 0.07 dB from the line, and this
    test asserted that agreement.  It was the hold: on the Da Dalt loop the
    same reading was 5.3 dB above the line.)"""
    from pllsim.blocks.loopfilter import LoopFilter
    pll = _pll(STOCK, 2e-3)
    c = pll.cfg
    line, dt_pfd = pll._doubler_line(LoopFilter(c.filt, 1 / c.fref), c.osc.gain)
    edges = 2 * np.pi * c.fout * abs(abs(c.ref_doubler_duty_err) / c.fref - dt_pfd)
    ref = pll.simulate(40_000, seed=1, noise=False)
    fine = _pll(STOCK, 2e-3).simulate(40_000, seed=1, noise=False, fine_oversample=16)
    assert line == pytest.approx(pll.analyze().spurs_analytic[_key(pll)], abs=1e-9)
    assert ref.spurs_fft[c.fref / 2] == pytest.approx(20 * np.log10(edges / 2), abs=0.05)
    assert fine.spurs_fft[c.fref / 2] == pytest.approx(line, abs=0.05)
    assert ref.spurs_fft[c.fref / 2] - line == pytest.approx(1.14, abs=0.05)


@pytest.mark.fine_heavy
def test_reference_rate_reading_says_what_it_is():
    """Three presets read 1.1 and 0.8 dB above the oversampled record and
    21 dB below it: the bin holds every odd multiple of fref/2 as they add
    at the sampling instants, not the line -- and on a loop whose images
    cancel there (Da Dalt, L(z=-1) = -4e-6) that is nearly nothing."""
    pll = _pll("bench_dadalt03_cppll_311m_2p488g", 5e-3)
    half = pll.cfg.fref / 2
    ref = pll.simulate(40_000, seed=1, noise=False)
    fine = pll.simulate(40_000, seed=1, noise=False, fine_oversample=16)
    assert fine.spurs_fft[half] == pytest.approx(
        pll.analyze().spurs_analytic[_key(pll)], abs=0.05)
    assert ref.spurs_fft[half] - fine.spurs_fft[half] < -15.0
    assert [n for n in ref.notes if HALF_RATE_PHRASE in n]
    assert not [n for n in fine.notes if HALF_RATE_PHRASE in n]
    # and no such note on a run with nothing at half the rate
    assert not [n for n in make_pll(STOCK).simulate(8_000, seed=1).notes
                if HALF_RATE_PHRASE in n]


# ------------------------------------------------------------- fractional-N
def test_fractional_n_is_flagged_not_modelled():
    """cppll_frac_38p4m_6g at 0.5 %: simulate() 167 -> 463 fs, 432 fs of it
    with every noise source off; analyze() 188 -> 193 fs.  Residue folding,
    not in the budget -- so the model has to say so."""
    pll = _pll("cppll_frac_38p4m_6g", 5e-3)
    ar = pll.analyze()
    assert [n for n in ar.notes if "folds in band" in n]
    assert not [n for n in _pll(STOCK, 5e-3).analyze().notes if "folds in band" in n]
    entry = next(b for b in BOUNDARIES if b.code == "doubler-fracn")
    ctx = dict(ar=None, sim=None, band=(1e5, 1e6), n_cycles=1)
    assert entry.applies(BoundaryContext(pll=pll, **ctx))
    assert not entry.applies(BoundaryContext(pll=_pll(STOCK, 5e-3), **ctx))
    assert not entry.applies(BoundaryContext(
        pll=make_pll("cppll_frac_38p4m_6g"), **ctx))
    quiet = pll.simulate(100_000, seed=1, noise=False).jitter_fs
    assert quiet > 300.0          # 431.8 measured; 1.2 fs on the integer loop
    assert _pll(STOCK, 5e-3).simulate(100_000, seed=1, noise=False).jitter_fs < 5.0
