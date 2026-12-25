"""Multiplying DLL (MDLL).

The ILCM's limiting case: once per reference period the oscillator edge is
not merely pulled toward the reference — it is REPLACED by the clean
reference edge (mux select).  Accumulated oscillator jitter is therefore
reset to zero every Tref, and only the intra-period accumulation survives:

    theta_osc(t) = W(t) - W(t_k)   for t in [t_k, t_k+1)

i.e. the oscillator noise sees  NTF = 1 - ZOH(f)  (sample-and-subtract),
|NTF| ~ pi f/fref at low offset — a highpass with corner ~ fref/pi, far more
aggressive than any realizable PLL bandwidth.  The reference path is a flat
xN up to Nyquist (ZOH-shaped).

A digital tuning loop (bang-bang PD on the pre-select error, integrator on
the DCO word) keeps the ring's free-running period at Tvco: its residual
frequency error produces the deterministic per-period phase ramp and hence
the fref spur — exactly the ILCM mechanism, with the same sawtooth analytic.

Time domain: per reference cycle, exact.  Between selects the ring
accumulates (f_free - N fref) drift + open-loop noise; at the select instant
the phase error is replaced by the reference/mux error.  Intra-period
oversampled recording (analytic ramp) exposes the fref spur and the true
sawtooth-of-random-walk noise floor.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ..blocks.oscillator import OscConfig, Oscillator, osc_freq_law
from ..core.colored import synth_from_psd
from ..core.engine import postprocess
from ..core.freqresp import FreqResponse, LoopMetrics, default_grid
from ..core.jit import kernel, sgn
from ..core.jitter import ipn_dbc, rms_jitter_fs
from ..core.noise import NoisePath, NoiseSource, output_psd
from ..core.results import AnalysisResult, SimResult
from .base import (
    PLLBase,
    add_pull_offset,
    attach_fine,
    flicker_corner_hz,
    free_error_notes,
    no_fine_note,
    osc_law_args,
    osc_table_notes,
    pull_hz,
    pull_notes,
    pull_spur,
    reference_rise,
    reference_source,
    supply_ripple_v,
    word_range_notes,
)
from .ilcm import injection_spur_dbc

TWOPI = 2.0 * np.pi


@dataclass
class MDLLConfig:
    fref: float
    fout: float                      # N * fref
    osc: OscConfig                   # ring: f0 free-running, gain = Hz/LSB
    mux_jitter_rms_s: float = 50e-15   # select-path/mux random jitter
    ref_pn_dbchz: float = -155.0
    ref_pn_fc: float = 20e3
    ref_pn_slope: float = 10.0        # rise below the corner [dB/dec]; XO: 20-30
    # digital tuning loop: bang-bang PD on the pre-select error driving an
    # integrator on the DCO word (step size in LSB per reference cycle)
    tune_ki_lsb: float = 0.02
    int_band: tuple[float, float] = (1e3, 100e6)

    def __post_init__(self):
        if self.osc.n_bands > 1:
            raise ValueError("MDLL models no coarse-band search: "
                             "its ring is tuned by the digital word alone")
        if self.osc.nl1 or self.osc.nl2:
            # Same reason the ADPLL refuses them: the ring is tuned by an
            # integer word in LSB and nl1/nl2 are per-volt coefficients.
            # Accepted, nl1 = 0.5 took simulate() from 281 fs to 21 ns while
            # analyze() did not move (dial audit, MDLLNL).
            raise ValueError(
                "MDLL does not model DCO nonlinearity: OscConfig nl1/nl2 are "
                "per-volt coefficients and the tuning word is in LSB; "
                "analyze() uses no tuning law and the engine would compute "
                "garbage")

    @property
    def n_mult(self) -> int:
        n = self.fout / self.fref
        if abs(n - round(n)) > 1e-9:
            raise ValueError("MDLL requires integer fout/fref")
        return int(round(n))

    def unused_fields(self) -> dict[str, str]:
        """Form paths this architecture can never use, and why (see
        ILCMConfig.unused_fields)."""
        bank = ("the MDLL models no coarse-band search: the ring is tuned by "
                "the digital word alone, one band is the only bank it "
                "accepts, so no band step can act")
        return {"osc.n_bands": bank, "osc.band_step_hz": bank}

    def word_for(self, e_free: float) -> float:
        """Tuning word [LSB] that cancels a free-running error ``e_free``."""
        return -e_free / self.osc.gain

    def residual_error_hz(self, e_free: float) -> float:
        """Frequency error the LOCKED loop is left with, given the ring's
        free-running error ``e_free`` [Hz].

        None while the tuning integrator runs: it moves the word until the
        pre-select error changes sign.  All of it when tune_ki_lsb = 0
        freezes the word, and what the word cannot reach when it rails at
        osc.v_min / v_max (the law clamps the word; the integrator winds up
        behind it).
        """
        tuning = self.tune_ki_lsb > 0
        want = self.word_for(e_free) if tuning else 0.0
        word = want
        lo, hi = self.osc.v_min, self.osc.v_max
        if lo is not None and word < lo:
            word = lo
        if hi is not None and word > hi:
            word = hi
        if tuning and word == want:
            return 0.0
        return e_free + self.osc.gain * word


@kernel
def mdll_kernel(n_cycles: int, tref: float, fout: float, f_free_error: float,
                pushing: float, f0: float, gain: float, nl1: float, nl2: float,
                band_step: float, n_bands: int, v_lo: float, v_hi: float,
                v_sup: np.ndarray, f_pull: np.ndarray, osc_noise: np.ndarray,
                jit_ref: np.ndarray, noise_on: bool, mux_jitter: float, zn: np.ndarray,
                calibration: bool, tune_ki: float, m_os: int, fine: np.ndarray,
                phase_err: np.ndarray, freq_out: np.ndarray, ctrl: np.ndarray) -> int:
    """One reference cycle per iteration: drift, edge replacement, digital
    tuning.  Returns the normal draws consumed."""
    prev_on = 0.0
    e = 0.0                       # output phase error at select instants
    tune_acc = 0.0                # DCO integrator [LSB]
    zi = 0
    for nn in range(n_cycles):
        d_osc = osc_noise[nn] - prev_on
        prev_on = osc_noise[nn]
        f_free = (osc_freq_law(tune_acc, 0, f0, gain, nl1, nl2, band_step, n_bands,
                               v_lo, v_hi)
                  + f_free_error + pushing * v_sup[nn] + f_pull[nn])
        dphi_drift = TWOPI * (f_free - fout) * tref
        e_pre = e + dphi_drift + d_osc
        if m_os > 1:
            for k in range(m_os):
                fine[nn * m_os + k] = e + (dphi_drift + d_osc) * k / m_os
        # edge replacement: output phase becomes the reference/mux edge
        phi_inj = TWOPI * fout * jit_ref[nn]
        if noise_on and mux_jitter > 0:
            phi_inj += TWOPI * fout * (mux_jitter * zn[zi])
            zi += 1
        # digital tuning loop observes the pre-select error (BB + integ.)
        if calibration:
            tune_acc -= tune_ki * sgn(e_pre - phi_inj)
        e = phi_inj

        phase_err[nn] = e
        freq_out[nn] = f_free
        ctrl[nn] = tune_acc
    return zi


class MDLL(PLLBase):
    def __init__(self, cfg: MDLLConfig):
        self.cfg = cfg

    # ------------------------------------------------------------- analyze
    def analyze(self, f: np.ndarray | None = None,
                f_free_error: float = 0.0) -> AnalysisResult:
        """f_free_error is added to the ring's own free-running error
        (osc.f0 - fout), exactly as simulate()'s argument of the same name
        is; the tuning word takes it out unless tune_ki_lsb = 0
        (MDLLConfig.residual_error_hz).  It used to be reported as a spur
        and, in the same breath, as the word that removes it.
        """
        c = self.cfg
        if f is None:
            f = default_grid(1e2, 1e9)
        n = c.n_mult
        # oscillator: sample-and-subtract NTF = 1 - ZOH (edge replacement)
        ntf_osc = 1.0 - FreqResponse.zoh(f, c.fref)
        ntf_osc = FreqResponse(f, np.where(f < 0.5 * c.fref, ntf_osc.h, 1.0))
        # reference & mux: flat to the output (xN), ZOH images beyond Nyquist
        zoh = FreqResponse.zoh(f, c.fref)

        paths = [
            NoisePath(c.osc.phase_source("ring"), ntf_osc),
            NoisePath(reference_source(c), zoh * n),
            NoisePath(NoiseSource(name="mux_jitter", unit="rad^2/Hz",
                                  level=2.0 * (TWOPI * c.fout
                                               * c.mux_jitter_rms_s) ** 2
                                  / c.fref), zoh),
        ]
        bd = output_psd(paths, f)
        jit = rms_jitter_fs(f, bd["total"], c.fout, *c.int_band)
        f_c = c.fref / np.pi
        m = LoopMetrics(f_ugb=f_c, pm_deg=float("nan"), gm_db=float("inf"),
                        f_3db=f_c, peaking_db=0.0, n_crossings=1)
        e_free = (c.osc.f0 - c.fout) + f_free_error
        resid = c.residual_error_hz(e_free)
        dphi = TWOPI * resid / c.fref
        # nothing to report without a residual frequency error to make a
        # sawtooth out of; -600 dBc reads as "spurless by design"
        spurs = ({"ref_spur": injection_spur_dbc(dphi, 1.0)}
                 if resid else {})
        spurs.update(pull_spur(c.osc, ntf_osc))
        notes = [f"edge replacement: oscillator noise highpassed with corner "
                 f"~fref/pi = {f_c / 1e6:.1f} MHz (beta=1 limit of the ILCM)"] \
            + pull_notes(c.osc) + osc_table_notes(c.osc, f)
        if c.tune_ki_lsb > 0:
            # the word the loop needs is the one that cancels the error; if
            # it rails, that note says so and the spur is what is left over
            word = c.word_for(e_free)
            railed = word_range_notes(c.osc, word)
            notes += railed or free_error_notes(
                e_free, c.fref / 2.0, f"tuning word ({word:+.4g} LSB)")
        else:
            notes += free_error_notes(e_free, c.fref / 2.0)
        return AnalysisResult(f=f, f0=c.fout, pn_breakdown=bd, loop=m,
                              jitter_fs=jit,
                              ipn_dbc=ipn_dbc(f, bd["total"], *c.int_band),
                              int_band=c.int_band, spurs_analytic=spurs,
                              ntfs={"ntf_osc": ntf_osc, "zoh": zoh},
                              notes=notes)

    # ------------------------------------------------------------ simulate
    def simulate(self, n_cycles: int, *, noise: bool = True, calibration: bool = True,
                 seed: int = 0, f_free_error: float = 0.0,
                 supply_ripple: tuple[float, float] | None = None,
                 fine_oversample: int = 4) -> SimResult:
        c = self.cfg
        _ = c.n_mult      # validates the integer multiple; raises if not
        rng = np.random.default_rng(seed)
        tref = 1.0 / c.fref
        v_sup = supply_ripple_v(supply_ripple, n_cycles, tref)
        f_pull = pull_hz(c.osc, n_cycles, tref)

        osc = Oscillator(c.osc, c.fref, rng, noise=noise)
        jit_ref = (synth_from_psd(
            reference_source(c).psd,
            c.fref, n_cycles, rng) / (TWOPI * c.fref)) if noise else np.zeros(n_cycles)

        osc_noise = osc.noise_steps(n_cycles) if noise else np.zeros(n_cycles)
        phase_err = np.empty(n_cycles)
        freq_out = np.empty(n_cycles)
        ctrl = np.empty(n_cycles)
        m_os = max(int(fine_oversample), 1)
        fine_rec = np.empty(n_cycles * m_os) if m_os > 1 else np.empty(0)
        # one standard-normal draw per cycle at most (the mux jitter)
        zn = (rng.standard_normal(n_cycles)
              if noise and c.mux_jitter_rms_s > 0 else np.zeros(0))
        args: tuple[Any, ...] = (n_cycles, tref, float(c.fout), float(f_free_error),
                    float(c.osc.pushing_hz_v), *osc_law_args(c.osc), v_sup, f_pull,
                    osc_noise, jit_ref, bool(noise), float(c.mux_jitter_rms_s), zn,
                    bool(calibration), float(c.tune_ki_lsb), m_os, fine_rec, phase_err,
                    freq_out, ctrl)
        mdll_kernel(*args)
        fine: np.ndarray | None = fine_rec if m_os > 1 else None

        t = np.arange(n_cycles) * tref
        sim = SimResult(fs=c.fref, f0=c.fout, t=t, phase_err_out=phase_err,
                        freq_out=freq_out, ctrl=ctrl, lock_time_s=None)
        sim.cal_traces["tune_acc"] = ctrl.copy()
        sim = postprocess(sim, int_band=c.int_band,
                          spur_offsets=add_pull_offset(None, c.osc, c.fref),
                          flicker_corner_hz=flicker_corner_hz(c),
                          ref_rise=reference_rise(c))
        if noise:
            sim.notes.extend(osc_table_notes(c.osc, fs=c.fref, n=n_cycles))
        # edge replacement zeroes the error every Tref, so a ref-rate record
        # sees only the mux/ref term and misses the whole intra-period build-up
        if fine is not None:
            return attach_fine(sim, fine, m_os, c.fref, c.int_band,
                               add_pull_offset(None, c.osc, c.fref))
        return no_fine_note(sim)
