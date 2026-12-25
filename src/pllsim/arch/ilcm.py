"""Injection-locked clock multiplier (ILCM).

Per-reference-cycle realignment model — exact for pulse injection:

    e[n+1] = (1-beta) * (e[n] + dphi_drift + phi_osc[n]) + beta * phi_inj[n]

  e          oscillator phase error at the injection instant [rad]
  beta       realignment factor (0..1); LC: beta ~ derived from Iinj/Iosc & Q
  dphi_drift 2π (f_free - N fref) Tref  — frequency-error phase ramp
  phi_osc    open-loop oscillator phase noise accumulated over one Tref
  phi_inj    reference edge noise + injection timing error, in rad at fout

Frequency domain (z = e^{j2πf/fref}) follows directly:
  oscillator noise NTF  Hosc(z) = (1-beta)/(1 - (1-beta) z^-1)   (highpass-ish)
  reference/timing NTF  Hinj(z) = beta/(1 - (1-beta) z^-1)       (lowpass), xN
  injection "bandwidth" ~ -fref·ln(1-beta)/(2π) ~ beta·fref/(2π) for small beta.

Lock range: the injection realigns toward the NEAREST edge (wrap at +/-pi),
so steady state requires |dphi_drift/beta| < pi  =>  |f_free - N fref| <
beta*fref/2.  LC-tank cross-check: Δf_L = f0 · Iinj/(2 Q Iosc).

Injection spur: the steady-state sawtooth phase ripple e* = dphi_drift(1-beta)/beta
peak-to-peak dphi_drift; first Fourier coefficient of the sawtooth at fref
offset: spur ≈ 20 log10(dphi_ripple_fundamental/2).

The FTL (bang-bang frequency tracking of f_free) keeps dphi_drift near zero —
its residual sets the spur, which ex06 sweeps.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..blocks.oscillator import OscConfig, Oscillator
from ..calibration.ftl import FTL, InjTimingCal, ftl_step, inj_timing_step
from ..core.colored import synth_from_psd
from ..core.engine import postprocess
from ..core.freqresp import FreqResponse, LoopMetrics, default_grid
from ..core.jit import kernel, sgn
from ..core.jitter import ipn_dbc, rms_jitter_fs
from ..core.noise import FlickerFloorPhase, NoisePath, output_psd
from ..core.results import AnalysisResult, SimResult
from .base import (
    PLLBase,
    add_pull_offset,
    attach_fine,
    flicker_corner_hz,
    free_error_notes,
    no_fine_note,
    osc_table_notes,
    pull_hz,
    pull_notes,
    pull_spur,
    reference_rise,
    reference_source,
    supply_ripple_v,
)

TWOPI = 2.0 * np.pi


@dataclass
class ILCMConfig:
    fref: float
    fout: float                     # N * fref
    osc: OscConfig                  # f0 = free-running frequency
    beta: float = 0.5               # realignment factor
    q_tank: float | None = None     # LC: report Adler lock range for cross-check
    i_ratio: float | None = None    # Iinj/Iosc for the Adler cross-check
    inj_jitter_rms_s: float = 20e-15   # injection path random jitter
    ref_pn_dbchz: float = -160.0
    ref_pn_fc: float = 20e3
    ref_pn_slope: float = 10.0        # rise below the corner [dB/dec]; XO: 20-30
    ftl: bool = True
    ftl_f_lsb: float = 50e3         # frequency DAC LSB
    ftl_mu: float = 1.0
    ftl_det_offset_s: float = 0.0   # FTL detector input-referred offset: the
                                    # FTL then parks with a residual drift,
                                    # which IS the injection spur (ex06)
    timing_cal: bool = False        # InjTimingCal corrects that offset
    timing_cal_step_s: float = 50e-15
    int_band: tuple[float, float] = (1e3, 100e6)

    def __post_init__(self):
        if self.osc.n_bands > 1:
            raise ValueError("ILCM models no coarse-band search: "
                             "its oscillator runs free and the FTL corrects it in Hz")
        # The FTL corrects the free-running frequency directly in Hz
        # (ftl_f_lsb), so this architecture never evaluates a control-voltage
        # law: OscConfig's tuning knobs would be accepted and ignored.
        #
        # pushing_hz_v is not one of them.  It was in this list from 2026-08
        # to 2026-12, with the message "would have no effect", while the
        # kernel has applied pushing * v_sup to the free-running frequency
        # all along and tests/test_conventions.py proved it did -- by
        # assigning the oscillator past this validation.  The refusal made
        # supply_ripple unusable on the ILCM from any form or config file
        # (dial audit, OPTS: the audit first read that as "the option is
        # ignored" and refused the option; the refusal was the defect).
        o = self.osc
        ignored = [n for n in ("nl1", "nl2")
                   if getattr(o, n, 0.0)] \
            + [n for n in ("v_min", "v_max") if getattr(o, n, None) is not None]
        if ignored:
            raise ValueError(
                f"ILCM does not evaluate a tuning law, so OscConfig "
                f"{', '.join(ignored)} would have no effect: its FTL corrects "
                "the free-running frequency directly in Hz (ftl_f_lsb), and "
                "the injection sets the bandwidth")

    def unused_fields(self) -> dict[str, str]:
        """Form paths this architecture can never use, and why.

        The fields exist because OscConfig is shared; nothing here reads
        them, in either domain or in the export (dial audit, INERT).  The
        forms hide them, an old config file that carries them still loads,
        and an explicit edit is refused with the reason
        (guiutil.enumerate_fields / apply_overrides).
        """
        bank = ("the ILCM models no coarse-band search: one band is the "
                "only bank it accepts, so no band step can act")
        return {
            "osc.gain": "the ILCM evaluates no tuning law: its FTL corrects "
                        "the free-running frequency directly in Hz "
                        "(ftl_f_lsb), so a tuning gain has nothing to scale",
            # n_bands with it: its only accepted value is 1, and with the
            # step hidden a 2 typed into the form was refused for a
            # band_step_hz the form no longer shows
            "osc.n_bands": bank,
            "osc.band_step_hz": bank,
        }

    @property
    def n_mult(self) -> int:
        n = self.fout / self.fref
        if abs(n - round(n)) > 1e-9:
            raise ValueError("ILCM requires integer fout/fref")
        return int(round(n))

    def lock_range_hz(self) -> float:
        """Discrete realignment lock bound on |f_free - N fref|.

        The injection realigns toward the NEAREST output edge (phase wraps at
        +/-pi): steady state needs |dphi_drift / beta| < pi, i.e.
        |f_free - N fref| < beta * fref / 2.
        """
        return self.beta * self.fref / 2.0

    def residual_error_hz(self, e_free: float) -> float:
        """Frequency error the LOCKED loop is left with, given the
        oscillator's free-running error ``e_free`` [Hz].

        Without the FTL nothing moves the oscillator, so it is all of it.
        With the FTL the error is nulled -- as the FTL *measures* it: the
        loop parks where drift/beta + 2 pi fout t_off = 0, so a detector
        offset t_off leaves -beta * fout * fref * t_off behind (-1.8 MHz for
        1 ps here; simulate() parks at -1.799 MHz), and timing_cal removes
        that too.  The bang-bang step itself (ftl_f_lsb) is not in here.
        """
        if not self.ftl:
            return e_free
        if self.timing_cal:
            return 0.0
        return -self.beta * self.fout * self.fref * self.ftl_det_offset_s

    def adler_lock_range_hz(self) -> float | None:
        if self.q_tank and self.i_ratio:
            return self.fout * self.i_ratio / (2.0 * self.q_tank)
        return None


def injection_spur_dbc(dphi_drift: float, beta: float) -> float:
    """Spur at fref offset from the periodic sawtooth phase ripple."""
    ripple_pp = abs(dphi_drift)          # phase jumps by ~dphi_drift each Tref
    b1 = ripple_pp / np.pi               # sawtooth fundamental amplitude
    return float(20.0 * np.log10(max(b1 / 2.0, 1e-30)))


@kernel
def ilcm_kernel(n_cycles: int, tref: float, fout: float, f0: float, f_free_error: float,
                pushing: float, v_sup: np.ndarray, f_pull: np.ndarray,
                osc_noise: np.ndarray, jit_ref: np.ndarray, beta: float,
                noise_on: bool, inj_jitter: float, zn: np.ndarray,
                has_ftl: bool, ftl_st: np.ndarray, ftl_f_lsb: float, ftl_mu: float,
                ftl_mu_final: float, ftl_gear: float, ftl_det_offset: float,
                has_tcal: bool, tcal_st: np.ndarray, tcal_t_step: float, tcal_mu: float,
                m_os: int, fine: np.ndarray, phase_err: np.ndarray, freq_out: np.ndarray,
                ctrl: np.ndarray, ftl_trace: np.ndarray, tcal_trace: np.ndarray
                ) -> tuple[int, int]:
    """One reference cycle per iteration; see the module docstring for the
    realignment model.  Returns (cycle slips, normal draws consumed)."""
    prev_on = 0.0
    e = 0.0                       # phase error at injection instants [rad@fout]
    f_corr = 0.0                  # FTL frequency correction [Hz]
    n_slips = 0
    zi = 0
    for nn in range(n_cycles):
        d_osc = osc_noise[nn] - prev_on
        prev_on = osc_noise[nn]
        f_free = (f0 + f_free_error + f_corr + pushing * v_sup[nn] + f_pull[nn])
        dphi_drift = TWOPI * (f_free - fout) * tref
        e_pre = e + dphi_drift + d_osc          # drifted phase at injection
        if m_os > 1:
            # intra-period linear phase ramp from post-injection e to e_pre
            for k in range(m_os):
                fine[nn * m_os + k] = e + (dphi_drift + d_osc) * k / m_os
        phi_inj = TWOPI * fout * jit_ref[nn]
        if noise_on and inj_jitter > 0:
            phi_inj += TWOPI * fout * (inj_jitter * zn[zi])
            zi += 1
        # the pulse realigns toward the NEAREST output edge: wrap at +/-pi
        # (this nonlinearity is what limits the lock range to beta*fref/2)
        e_wrap = ((e_pre + math.pi) % TWOPI) - math.pi
        if abs(e_wrap - e_pre) > 1e-9:
            n_slips += 1
        e = (1.0 - beta) * e_wrap + beta * phi_inj    # realignment

        if has_ftl:
            # FD observes the pre-injection drift (replica/gated PD) plus
            # its input-referred offset; the FTL nulls the MEASURED drift
            t_off = ftl_det_offset + (tcal_st[0] if has_tcal else 0.0)
            drift_obs = (e_pre - e) / beta + TWOPI * fout * t_off
            f_corr = ftl_step(ftl_st, sgn(drift_obs), ftl_f_lsb, ftl_mu,
                              ftl_mu_final, ftl_gear)
            ftl_trace[nn] = f_corr
            if has_tcal:
                # second detector: the injection's own phase jump sees the
                # TRUE drift and bang-bang corrects the offset
                tcal_trace[nn] = inj_timing_step(tcal_st, e_pre - e, tcal_t_step,
                                                 tcal_mu)
        phase_err[nn] = e
        freq_out[nn] = f_free
        ctrl[nn] = f_corr
    return n_slips, zi


class ILCM(PLLBase):
    def __init__(self, cfg: ILCMConfig):
        self.cfg = cfg

    # ------------------------------------------------------------- analyze
    def analyze(self, f: np.ndarray | None = None,
                f_free_error: float = 0.0) -> AnalysisResult:
        """f_free_error is added to the oscillator's own free-running error
        (osc.f0 - fout), exactly as simulate()'s argument of the same name
        is.  What the locked loop keeps of it is the configuration's doing
        (ILCMConfig.residual_error_hz): nothing with the FTL on, all of it
        with the FTL off.  It used to be taken as a residual whatever the
        FTL did, and osc.f0 was not read at all.
        """
        c = self.cfg
        if f is None:
            f = default_grid(1e2, 1e9)
        n = c.n_mult
        b = c.beta
        zinv = np.exp(-2j * np.pi * f / c.fref)
        den = 1.0 - (1.0 - b) * zinv
        # the oscillator enters as per-cycle phase INCREMENTS w[n] (differenced
        # random walk): e(z) = (1-b) w(z)/den, and S_w = |1-z^-1|^2 S_phi,open
        # => phase-PSD NTF = (1-b)(1-z^-1)/den  (highpass, -> (1-b)/b · 2πf/fref)
        h_osc = FreqResponse(f, (1.0 - b) * (1.0 - zinv) / den)
        h_inj = FreqResponse(f, b / den)
        # continuous oscillator beyond fref/2: images not physical
        h_osc_eff = FreqResponse(f, np.where(f < c.fref / 2, h_osc.h, 1.0))

        paths = [
            NoisePath(c.osc.phase_source("osc"), h_osc_eff),
            NoisePath(reference_source(c),
                      h_inj * n),
            NoisePath(FlickerFloorPhase(name="inj_jitter", unit="rad^2/Hz",
                                        level=2.0 * (TWOPI * c.fout
                                                     * c.inj_jitter_rms_s) ** 2
                                        / c.fref, fc=0.0),
                      h_inj),
        ]
        bd = output_psd(paths, f)
        jit = rms_jitter_fs(f, bd["total"], c.fout, *c.int_band)

        f_bw = -c.fref * np.log(1.0 - b) / TWOPI
        m = LoopMetrics(f_ugb=f_bw, pm_deg=float("nan"), gm_db=float("inf"),
                        f_3db=f_bw, peaking_db=0.0, n_crossings=1)
        e_free = (c.osc.f0 - c.fout) + f_free_error
        resid = c.residual_error_hz(e_free)
        dphi = TWOPI * resid / c.fref
        # the spur IS the residual frequency error; with none left there is
        # nothing to report, and -600 dBc reads as "spurless by design"
        spurs = ({"inj_spur_ref_offset": injection_spur_dbc(dphi, b)}
                 if resid else {})
        spurs.update(pull_spur(c.osc, h_osc_eff))
        notes = [f"lock range |f_free-N·fref| < {c.lock_range_hz() / 1e6:.1f} MHz "
                 f"(realignment bound)"] + pull_notes(c.osc) + osc_table_notes(c.osc, f)
        alr = c.adler_lock_range_hz()
        if alr is not None:
            notes.append(f"Adler LC cross-check lock range: {alr / 1e6:.1f} MHz")
        notes.append(f"injection bandwidth ~ {f_bw / 1e6:.2f} MHz (beta={b})")
        notes.extend(free_error_notes(
            e_free, c.lock_range_hz(),
            "frequency-tracking loop (ftl)" if c.ftl else None))
        if c.ftl and resid:
            notes.append(
                f"FTL detector offset {c.ftl_det_offset_s * 1e12:+.4g} ps parks "
                f"the loop {resid / 1e6:+.4g} MHz off (-beta*fout*fref*offset): "
                "that residual is the injection spur above, and timing_cal "
                "is what removes it")
        return AnalysisResult(f=f, f0=c.fout, pn_breakdown=bd, loop=m,
                              jitter_fs=jit,
                              ipn_dbc=ipn_dbc(f, bd["total"], *c.int_band),
                              int_band=c.int_band, spurs_analytic=spurs,
                              ntfs={"h_osc": h_osc, "h_inj": h_inj}, notes=notes)

    # ------------------------------------------------------------ simulate
    def simulate(self, n_cycles: int, *, noise: bool = True, calibration: bool = True,
                 seed: int = 0, f_free_error: float = 0.0,
                 supply_ripple: tuple[float, float] | None = None,
                 fine_oversample: int = 4) -> SimResult:
        """f_free_error: initial free-running frequency error [Hz], on top
        of the oscillator's own (osc.f0 - fout).

        fine_oversample=M > 1 additionally records the intra-period phase ramp
        at M points per Tref (analytic within a cycle — no time stepping), so
        the injection spur at fref offset is visible in the spectrum instead
        of aliasing to DC at reference-rate sampling.
        """
        c = self.cfg
        rng = np.random.default_rng(seed)
        tref = 1.0 / c.fref
        v_sup = supply_ripple_v(supply_ripple, n_cycles, tref)
        f_pull = pull_hz(c.osc, n_cycles, tref)
        _ = c.n_mult      # validates the integer multiple; raises if not
        b = c.beta

        osc = Oscillator(c.osc, c.fref, rng, noise=noise)
        ftl = FTL(f_lsb=c.ftl_f_lsb, mu=c.ftl_mu) if (c.ftl and calibration) else None
        tcal = InjTimingCal(t_step=c.timing_cal_step_s) \
            if (c.timing_cal and calibration) else None

        jit_ref = (synth_from_psd(
            reference_source(c).psd,
            c.fref, n_cycles, rng) / (TWOPI * c.fref)) if noise else np.zeros(n_cycles)

        osc_noise = osc.noise_steps(n_cycles) if noise else np.zeros(n_cycles)
        m_os = int(fine_oversample)
        fine_rec = np.empty(n_cycles * m_os) if m_os > 1 else np.empty(0)
        phase_err = np.empty(n_cycles)
        freq_out = np.empty(n_cycles)
        ctrl = np.empty(n_cycles)
        ftl_trace = np.empty(n_cycles if ftl is not None else 0)
        tcal_trace = np.empty(n_cycles if tcal is not None else 0)
        # one standard-normal draw per cycle at most (the injection jitter),
        # taken from a pool in the order the loop consumes it
        zn = (rng.standard_normal(n_cycles)
              if noise and c.inj_jitter_rms_s > 0 else np.zeros(0))
        args: tuple[Any, ...] = (
            n_cycles, tref, float(c.fout), float(c.osc.f0), float(f_free_error),
            float(c.osc.pushing_hz_v), v_sup, f_pull, osc_noise, jit_ref, float(b),
            bool(noise), float(c.inj_jitter_rms_s), zn,
            ftl is not None, ftl.st if ftl is not None else np.zeros(2),
            *(ftl.params() if ftl is not None else (0.0, 0.0, float("nan"), -1.0)),
            float(c.ftl_det_offset_s), tcal is not None,
            tcal.st if tcal is not None else np.zeros(1),
            float(c.timing_cal_step_s), float(tcal.mu) if tcal is not None else 0.0,
            m_os, fine_rec, phase_err, freq_out, ctrl, ftl_trace, tcal_trace)
        n_slips, _ = ilcm_kernel(*args)
        if ftl is not None:
            ftl.trace.extend(ftl_trace.tolist())
        if tcal is not None:
            tcal.trace.extend(tcal_trace.tolist())
        fine: np.ndarray | None = fine_rec if m_os > 1 else None

        t = np.arange(n_cycles) * tref
        sim = SimResult(fs=c.fref, f0=c.fout, t=t, phase_err_out=phase_err,
                        freq_out=freq_out, ctrl=ctrl, lock_time_s=None)
        sim.extra["slips"] = n_slips
        if ftl is not None:
            sim.cal_traces["ftl_fcorr"] = ftl_trace
        if tcal is not None:
            sim.cal_traces["inj_timing"] = tcal_trace
        sim = postprocess(sim, int_band=c.int_band,
                          spur_offsets=add_pull_offset(None, c.osc, c.fref),
                          flicker_corner_hz=flicker_corner_hz(c),
                          ref_rise=reference_rise(c))
        if noise:
            sim.notes.extend(osc_table_notes(c.osc, fs=c.fref, n=n_cycles))
        # realignment resets the accumulated phase once per reference period,
        # so ref-rate sampling sees only the residual AT the edge and misses
        # what built up in between
        if fine is not None:
            return attach_fine(sim, fine, m_os, c.fref, c.int_band,
                               add_pull_offset(None, c.osc, c.fref))
        return no_fine_note(sim)
