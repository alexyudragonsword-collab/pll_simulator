"""Loop synthesis hits its targets; bandwidth sweep is U-shaped."""
import numpy as np
import pytest

from pllsim.arch.adpll import ADPLL, ADPLLConfig, DLFConfig
from pllsim.arch.cppll import CPPLL, CPPLLConfig
from pllsim.arch.spll import SPLL, SPLLConfig
from pllsim.arch.sspll import SSPLL, SSPLLConfig
from pllsim.blocks.chargepump import CPConfig
from pllsim.blocks.oscillator import OscConfig
from pllsim.blocks.sampler import SamplerConfig
from pllsim.blocks.tdc import TDCConfig
from pllsim.synth import (
    cppll_kdet,
    design_adpll_dlf,
    design_cp_filter,
    design_spll_filter,
    design_sspll_filter,
    sweep_bandwidth,
)

OSC = OscConfig(f0=4.75e9, gain=60e6, pn_dbchz=-122.0, pn_foffset=1e6,
                pn_f1f3=3e5, pn_floor_dbchz=-155.0)
CP = CPConfig(icp=1.5e-3, mismatch_pct=2.0, leakage_a=1e-9, t_reset=200e-12)


@pytest.mark.parametrize("f_ugb,pm", [(0.5e6, 55), (1e6, 58), (2e6, 62)])
def test_cp_filter_hits_targets(f_ugb, pm):
    filt = design_cp_filter(cppll_kdet(CP.icp, 250), OSC.gain, f_ugb, pm, 19.2e6)
    ar = CPPLL(CPPLLConfig(fref=19.2e6, fout=4.8e9, osc=OSC, cp=CP, filt=filt,
                           ref_pn_dbchz=-162.0)).analyze()
    # measured 2026-09-10: the continuous-time design lands within 0.02 %,
    # 0.06 % and 0.13 % of the three UGB targets and 0.03-0.16 deg of the
    # phase margins.  6 % / 3.5 deg is the bound for a loop whose UGB
    # approaches fref/10, where the sampled-loop term the synthesis does not
    # model starts to show -- not the accuracy at these three points
    assert abs(ar.loop.f_ugb / f_ugb - 1) < 0.06
    assert abs(ar.loop.pm_deg - pm) < 3.5


def test_sspll_filter_synthesis_in_discrete_loop():
    """Discrete-aware synthesis hits the target on the exact SSPLL model."""
    s = SamplerConfig(amp_v=0.4, c_samp=60e-15, gm=1e-3, pulse_width=150e-12,
                      pedestal_v=1e-3)
    k_q = s.amp_v * s.gm * s.pulse_width          # C/rad
    filt = design_sspll_filter(k_q, OSC.gain, 1e6, 62, 19.2e6)
    ar = SSPLL(SSPLLConfig(fref=19.2e6, fout=4.8e9, osc=OSC, sampler=s,
                           filt=filt, ref_pn_dbchz=-162.0)).analyze()
    # measured -1.7 % on UGB and -2.2 deg on PM: the discrete-aware synthesis
    # against the exact sampled SSPLL model at UGB/fref = 1/19, where the
    # difference between the two is real.  This is the one call in the file
    # that uses most of the window, so tightening it would be false precision
    assert abs(ar.loop.f_ugb / 1e6 - 1.0) < 0.06
    assert abs(ar.loop.pm_deg - 62) < 3.5


def test_adpll_dlf_hits_targets():
    a, r = design_adpll_dlf(100e6, 1.5e6, 60, iir_lambdas=(0.5,))
    cfg = ADPLLConfig(fref=100e6, fout=100.503 * 100e6,
                      osc=OscConfig(f0=10e9, gain=20e3, pn_dbchz=-112,
                                    pn_foffset=1e6, pn_f1f3=4e5,
                                    pn_floor_dbchz=-150),
                      dlf=DLFConfig(alpha=a, rho=r, iir_lambdas=(0.5,)),
                      tdc=TDCConfig(t_res=0.5e-12, n_bits=8),
                      ref_pn_dbchz=-158.0)
    ar = ADPLL(cfg).analyze()
    # measured exact to four decimals both ways: the DLF design and the
    # z-domain analysis are the same closed form, so this pins the wiring
    assert abs(ar.loop.f_ugb / 1.5e6 - 1) < 0.06
    assert abs(ar.loop.pm_deg - 60) < 3.5


def test_bandwidth_sweep_u_shape():
    def make(bw):
        filt = design_cp_filter(cppll_kdet(CP.icp, 250), OSC.gain, bw, 58, 19.2e6)
        return CPPLL(CPPLLConfig(fref=19.2e6, fout=4.8e9, osc=OSC, cp=CP,
                                 filt=filt, ref_pn_dbchz=-162.0))
    sw = sweep_bandwidth(make, np.logspace(np.log10(0.2e6), np.log10(2.2e6), 7))
    j = sw["jitter_fs"]
    i = int(np.argmin(j))
    assert 0 < i < len(j) - 1                 # interior optimum (U-shape)
    assert j[0] > j[i] and j[-1] > j[i]


def test_spll_filter_hits_targets():
    """The synthesized filter must land on (UGB, PM) in a real SPLL."""
    from pllsim import presets
    c = presets.spll_100m_8g().cfg
    s = c.sampler
    for ugb, pm in ((300e3, 60.0), (600e3, 55.0)):
        filt = design_spll_filter(s.amp_v, s.gm, s.pulse_width, c.n_div,
                                  c.osc.gain, ugb, pm, c.fref)
        ar = SPLL(SPLLConfig(fref=c.fref, fout=c.fout, osc=c.osc, sampler=s,
                             filt=filt, ref_pn_dbchz=c.ref_pn_dbchz,
                             int_band=c.int_band)).analyze()
        assert abs(ar.loop.f_ugb / ugb - 1) < 0.05
        assert abs(ar.loop.pm_deg - pm) < 3.0


def test_spll_filter_carries_the_divider_referral():
    """Forgetting the 1/N referral is a factor-N loop-gain error."""
    kw = dict(kvco_hz_v=60e6, f_ugb=3e5, pm_deg=60.0, fref=100e6)
    a = design_spll_filter(0.8, 10e-3, 1e-9, 80.0, **kw)
    b = design_spll_filter(0.8, 10e-3, 1e-9, 160.0, **kw)
    # twice the division ratio halves the detector gain, so the synthesizer
    # must halve the capacitance to hold the same UGB
    assert abs(a.c1 / b.c1 - 2.0) < 0.05
    assert abs(b.r2 / a.r2 - 2.0) < 0.05        # ... and double R2 for the zero


@pytest.mark.parametrize("name", ["cppll_19p2m_4p8g", "sspll_19p2m_4p8g",
                                  "spll_100m_8g", "adpll_100m_10p05g",
                                  "adpll_bb_100m_10p05g"])
def test_retune_loop_hits_the_target_on_every_architecture(name):
    from pllsim import presets
    from pllsim.synth import retune_loop
    pll = presets.ALL_PRESETS[name]()
    target = min(1e6, pll.cfg.fref / 20)
    m = retune_loop(pll, target).analyze().loop
    assert abs(np.log(m.f_ugb / target)) < 0.05


def test_retune_loop_refuses_the_filterless_architectures():
    """ILCM/MDLL bandwidth is edge realignment, not a filter — say so."""
    from pllsim import presets
    from pllsim.synth import retune_loop, sweepable_presets
    for name in ("ilcm_250m_12g", "mdll_150m_2p4g"):
        with pytest.raises(TypeError, match="no loop filter"):
            retune_loop(presets.ALL_PRESETS[name](), 1e6)
        assert name not in sweepable_presets()
    filterless = sum(1 for mk in presets.ALL_PRESETS.values()
                     if type(mk()).__name__ in ("ILCM", "MDLL"))
    assert filterless >= 2
    assert len(sweepable_presets()) == len(presets.ALL_PRESETS) - filterless


def test_bang_bang_retune_beats_the_normalized_coefficients():
    """A BB loop needs the Kbb-dependent gain, not the TDC coefficients."""
    from dataclasses import replace

    from pllsim import presets
    from pllsim.synth import design_adpll_dlf, retune_loop
    naive = presets.ALL_PRESETS["adpll_bb_100m_10p05g"]()
    a, r = design_adpll_dlf(naive.cfg.fref, 1e6, 55.0,
                            iir_lambdas=naive.cfg.dlf.iir_lambdas)
    naive.cfg.dlf = replace(naive.cfg.dlf, alpha=a, rho=r)
    assert naive.analyze().loop.f_ugb < 0.3e6        # ~75 kHz, not 1 MHz
    tuned = retune_loop(presets.ALL_PRESETS["adpll_bb_100m_10p05g"](), 1e6)
    assert abs(tuned.analyze().loop.f_ugb / 1e6 - 1) < 0.05
