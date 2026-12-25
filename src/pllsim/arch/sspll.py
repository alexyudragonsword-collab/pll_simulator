"""Sub-sampling PLL.

The VCO waveform is sampled directly by the reference edge — no divider in
the main loop.  The PD gain (A volts per rad of *output* phase) is what kills
the classic N^2 noise multiplication: charge-pump/gm and loop-filter noise
are NOT multiplied by N to the output.  Reference phase noise still is
(x N inherent to frequency multiplication).

A counter-based FLL acquires frequency (the SSPD alone has a capture range of
only ~loop-BW and false-lock points every pi of output phase) and hands off
with hysteresis.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..blocks.dtc import dtc_code, dtc_inl_s, dtc_time
from ..blocks.loopfilter import (
    RESISTOR_STREAM,
    FilterDesign,
    LoopFilter,
    lf_drive_fine,
    lf_pulse,
)
from ..blocks.oscillator import OscConfig, Oscillator, osc_freq
from ..blocks.sampler import (
    SamplerConfig,
    SamplingPD,
    pd_charge_det,
    pd_pulse_start,
    pd_sample_det,
    pd_segments,
)
from ..calibration.ftl import FLL_ACQ, FLL_STATE, FLLStateMachine, fll_step
from ..calibration.lms import CAL_VALUE, lms_step
from ..core.colored import synth_from_psd
from ..core.deltasigma import mash_residual, mash_step
from ..core.engine import detect_lock, postprocess
from ..core.freqresp import FreqResponse, default_grid, loop_metrics
from ..core.jit import kernel
from ..core.jitter import ipn_dbc, rms_jitter_fs
from ..core.noise import (
    NoisePath,
    SampledChargeNoise,
    SampledKTC,
    output_psd,
)
from ..core.results import AnalysisResult, SimResult
from .base import (
    PLLBase,
    add_pull_offset,
    attach_fine,
    cal_kernel_args,
    dtc_gain_error,
    dtc_kernel_args,
    dtc_start_gain_error,
    dtc_t_target_of,
    flicker_corner_hz,
    fll_kernel_args,
    mash_kernel_args,
    no_fine_note,
    operating_kvco,
    osc_law_args,
    osc_table_notes,
    pull_hz,
    pull_notes,
    pull_spur,
    reference_rise,
    reference_source,
    reject_unusable,
    run_band_select,
    supply_ripple_v,
    tuning_notes,
    tuning_sim_notes,
)
from .cppll import FracConfig

TWOPI = 2.0 * np.pi


@dataclass
class SSPLLConfig:
    fref: float
    fout: float                     # N*fref, or (N+frac)*fref with frac config
    osc: OscConfig
    sampler: SamplerConfig
    filt: FilterDesign
    ref_pn_dbchz: float = -160.0
    ref_pn_fc: float = 20e3
    ref_pn_slope: float = 10.0        # rise below the corner [dB/dec]; XO: 20-30
    fll_i: float = 200e-6
    fll_window: int = 64
    fll_engage: float = 3e6
    fll_release: float = 500e3
    frac: FracConfig | None = None  # DTC-assisted fractional-N
    int_band: tuple[float, float] = (1e3, 100e6)

    @property
    def n_mult(self) -> float:
        n = self.fout / self.fref
        if self.frac is None:
            if abs(n - round(n)) > 1e-9:
                raise ValueError("integer-N SSPLL requires integer fout/fref; "
                                 "provide FracConfig for fractional operation")
            return int(round(n))
        return n

    def __post_init__(self):
        self.sampler.check_fits(1.0 / self.fref)
        if self.frac is not None:
            if abs((self.fout / self.fref) % 1.0 - self.frac.frac) > 1e-6:
                raise ValueError(
                    f"fout/fref fractional part {(self.fout / self.fref) % 1.0:.6f} "
                    f"does not match FracConfig.frac {self.frac.frac}: the divider "
                    f"locks at (n_int + frac)*fref, not at fout -- change fout or "
                    f"frac together with fref")
            if self.frac.dtc is None:
                raise ValueError("fractional SSPLL requires a DTC in FracConfig "
                                 "(the sampler needs edge alignment)")
            if self.frac.dtc_lut_cal is not None:
                raise ValueError(
                    "dtc_lut_cal is wired for the CPPLL only. Its update"
                    " regresses the PD's TIMING error against the MASH"
                    " residue; this architecture's detector exposes a"
                    " different quantity, and wiring it naively measurably"
                    " made the INL spur WORSE with either update sign, so it"
                    " is refused rather than silently ignored.")
            if self.frac.mash_order != 1:
                raise ValueError(
                    "fractional SSPLL uses a 1st-order EFM: its residue spans "
                    "exactly 1 UI, matching a practical DTC range (measured "
                    "2026-09: a MASH-2 residue spans 2 UI and MASH-3 4 UI, "
                    "while the shipped DTCs cover 1.0-1.6 UI -- a higher order "
                    "needs a DTC of >= 2 UI plus a bipolar target mapping)")


@kernel
def sspll_kernel(n_cycles: int, tref: float, fout: float, f_floor: float,
                 band: int, f0: float, gain: float, nl1: float, nl2: float,
                 band_step: float, n_bands: int, v_lo: float, v_hi: float,
                 pushing: float, v_sup: np.ndarray, f_pull: np.ndarray,
                 osc_noise: np.ndarray, jit_ref: np.ndarray, noise_on: bool,
                 zn: np.ndarray,
                 has_mod: bool, mod_freq: np.ndarray, mod_dp_gain: float,
                 has_mash: bool, mash_order: int, mash_bits: int, mash_st: np.ndarray,
                 frac_word: int, dtc_range_s: float, dtc_t_res: float, dtc_code_max: int,
                 dtc_inl_poly: np.ndarray, dtc_has_sin: bool, dtc_sin_amp: float,
                 dtc_sin_cyc: float, dtc_sin_ph: float, dtc_jitter: float,
                 dtc_gain_error: float, has_drift: bool, dtc_gain_drift: np.ndarray,
                 has_cal: bool, cal_kind: int, cal_st: np.ndarray, cal_mu: float,
                 cal_mu_final: float, cal_gear: float, cal_ema: float, cal_center: bool,
                 cal_trace: np.ndarray,
                 has_fll: bool, fll_st: np.ndarray, fll_n_target: float, fll_fref: float,
                 fll_window: int, fll_engage: float, fll_release: float, fll_i: float,
                 fll_hyst: int,
                 pd_amp: float, pd_pedestal: float, pd_ktc_sigma: float, pd_gm: float,
                 pd_pw: float, pd_sig_q: float, pd_kick_q: float, pd_kick_delay: float,
                 pd_pulse_delay: float,
                 lf_x: np.ndarray, lf_ad: np.ndarray, lf_b: np.ndarray, lf_w: np.ndarray,
                 lf_v: np.ndarray, lf_vinv: np.ndarray, lf_vinv_b: np.ndarray,
                 lf_cm: np.ndarray,
                 lf_tmp: np.ndarray, lf_xe: np.ndarray, lf_xe0: np.ndarray,
                 m_os: int, fine: np.ndarray, f_sub: np.ndarray, seg_amp: np.ndarray,
                 seg_dur: np.ndarray, vs_sub: np.ndarray, vm_sub: np.ndarray,
                 phase_err: np.ndarray, freq_out: np.ndarray, vctrl_rec: np.ndarray,
                 fll_state: np.ndarray) -> int:
    """The sub-sampling loop, one reference cycle per iteration: the VCO
    phase at the (DTC-shifted) sampling instant, FLL or sampler charge into
    the filter, VCO.  Returns the normal draws consumed.

    ``fm`` is the oscillator's MEAN frequency over the period the filter has
    just been stepped through: it integrates its control voltage, so that is
    what moves the phase -- the sampled one and the recorded one alike --
    and what freq_out reports.

    The recorded phase is the phase at the sampling instant of the same
    iteration: advanced by the frequency the period ran at and by that
    period's own oscillator noise.  (It used to be advanced by the frequency
    of the period still to come, which put it one period ahead of the noise
    added to it.)  So phase_err[n] is the phase at instant n, and
    freq_out[n] / vctrl[n] are the frequency over, and the control voltage
    at the end of, the period that follows it:
    phase_err[n+1] - phase_err[n] = 2 pi (freq_out[n] - fout) Tref + the
    oscillator's step."""
    nlf = lf_x.shape[0]
    sub = tref / m_os
    pd_t0 = pd_pulse_start(pd_kick_q, pd_kick_delay, pd_pulse_delay, pd_pw)
    prev_on = 0.0
    phi_frac = 0.0          # VCO phase modulo 2pi at the sampling instant
    phi_out = 0.0
    prev_extra = 0.0
    phi_m = 0.0                     # accumulated modulation phase [rad]
    gain_corr = 1.0
    gain_err = dtc_gain_error
    zi = 0
    fm = osc_freq(lf_x[nlf - 1], band, v_sup[0], 0.0, pushing, f0, gain, nl1, nl2,
                  band_step, n_bands, v_lo, v_hi)
    for k in range(m_os):
        f_sub[k] = fm

    for nn in range(n_cycles):
        d_osc = osc_noise[nn] - prev_on
        prev_on = osc_noise[nn]
        # sampling-instant shift this cycle: ref jitter + DTC alignment
        extra = jit_ref[nn]
        if has_mod:
            # lowpass point: expect the VCO zero crossing at +phi_m —
            # sample earlier by phi_m (wrapped to one VCO period; a
            # wrap only renumbers the sampled edge).  One cycle behind
            # the direct point: fm carries mod_freq[nn-1] this cycle.
            phi_m += TWOPI * (mod_freq[nn - 1] if nn > 0 else 0.0) * tref
            phi_w = ((phi_m + math.pi) % TWOPI) - math.pi
            # convert with the CURRENT VCO frequency: using the nominal
            # fout leaks 2*pi*mod/f per wrap, data-correlated
            extra -= phi_w / (TWOPI * fm)
        residual_ui = 0.0
        if has_mash:
            if has_drift:
                gain_err = dtc_gain_drift[nn]
            residual_ui = mash_residual(mash_bits, mash_st)
            # EFM1 residue is one-sided in (-1, 0]: aim for a delay of
            # (1+residual)*Tvco in (0, Tvco], cancelling the DTC's internal
            # bipolar mid-range offset so no codes clip at zero
            t_target = (1.0 + residual_ui) / fout - dtc_range_s / 2.0
            code = dtc_code(t_target, dtc_range_s, gain_corr, dtc_t_res, dtc_code_max)
            inl = dtc_inl_s(code, dtc_code_max, dtc_inl_poly, dtc_has_sin, dtc_sin_amp,
                            dtc_sin_cyc, dtc_sin_ph)
            d = dtc_time(code, dtc_t_res, gain_err, inl)
            if noise_on and dtc_jitter > 0:
                d += dtc_jitter * zn[zi]
                zi += 1
            extra += d
        dt_period = tref + extra - prev_extra
        prev_extra = extra
        cycles = fm * dt_period + d_osc / TWOPI
        phi_frac = (phi_frac + TWOPI * cycles) % TWOPI
        # the record: the output phase at this sampling instant, from the
        # same frequency and the same oscillator step as the sampled one
        if m_os == 1:
            phi_out += TWOPI * (fm - fout) * tref + d_osc
        else:
            cs = 0.0
            for k in range(m_os):
                cs += TWOPI * (f_sub[k] - fout) * sub + d_osc / m_os
                fine[nn * m_os + k] = phi_out + cs
            phi_out = fine[(nn + 1) * m_os - 1]
        phase_err[nn] = phi_out

        dq = 0.0
        engaged = False
        if has_fll:
            dq += fll_step(fll_st, cycles, fll_n_target, fll_fref, fll_window, fll_engage,
                           fll_release, fll_i, fll_hyst)
            engaged = fll_st[FLL_STATE] == FLL_ACQ
        if not engaged:
            perr = ((phi_frac + math.pi) % TWOPI) - math.pi
            vs = pd_sample_det(perr, pd_amp, pd_pedestal)
            if noise_on:
                vs += pd_ktc_sigma * zn[zi]
                zi += 1
            q = pd_charge_det(vs, pd_gm, pd_pw)
            if noise_on:
                q += pd_sig_q * zn[zi]
                zi += 1
            # inverting gm: VCO phase ahead (perr>0) must pull vctrl down
            dq -= q
            if has_cal and has_mash:
                # under-delayed DTC samples early -> vs anti-correlates
                # with the residue; positive update needs err = -vs
                gain_corr = lms_step(cal_kind, cal_st, -vs, residual_ui, cal_mu,
                                     cal_mu_final, cal_gear, cal_ema, cal_center)
        if has_cal:
            cal_trace[nn] = cal_st[CAL_VALUE]
        if has_mash:
            mash_step(mash_order, mash_bits, mash_st, frac_word)
        if m_os == 1:
            if pd_t0 > 0.0:
                # the pulse starts late: the same step the oversampled branch
                # takes, read once.  (Its kickback stays out of this record,
                # as it always has: one sample per period cannot show it.)
                seg_amp[0] = 0.0
                seg_dur[0] = pd_t0
                seg_amp[1] = dq / max(pd_pw, 1e-12)
                seg_dur[1] = pd_pw
                lf_drive_fine(lf_x, lf_w, lf_v, lf_vinv, lf_vinv_b, tref, seg_amp,
                              seg_dur, 2, 1, 0.0, 0.0, vs_sub, vm_sub, lf_xe0, lf_xe)
                v_mean = vm_sub[0]
            else:
                v_mean = lf_pulse(lf_x, lf_ad, lf_b, lf_w, lf_v, lf_vinv, lf_vinv_b,
                                  lf_cm, dq / max(pd_pw, 1e-12), pd_pw, tref, lf_tmp,
                                  lf_xe)
            fm = max(osc_freq(v_mean, band, v_sup[nn], f_pull[nn], pushing, f0,
                              gain, nl1, nl2, band_step, n_bands, v_lo, v_hi), f_floor)
        else:
            # clock kickback and the gm pulse land at different instants;
            # that separation is the whole reference-spur mechanism here
            nseg = pd_segments(dq, pd_kick_q, pd_kick_delay, pd_pulse_delay, pd_pw,
                               seg_amp, seg_dur)
            lf_drive_fine(lf_x, lf_w, lf_v, lf_vinv, lf_vinv_b, tref, seg_amp, seg_dur,
                          nseg, m_os, 0.0, 0.0, vs_sub, vm_sub, lf_xe0, lf_xe)
            # each sub-interval at the mean of its own control voltage; the
            # period's frequency is their mean, so the phase the next sample
            # sees is the last one the record holds
            fm = 0.0
            for k in range(m_os):
                f_sub[k] = max(osc_freq(vm_sub[k], band, v_sup[nn], f_pull[nn], pushing,
                                        f0, gain, nl1, nl2, band_step, n_bands, v_lo,
                                        v_hi), f_floor)
                fm += f_sub[k] / m_os
        if has_mod:    # highpass point: direct VCO push
            fm += mod_freq[nn] * mod_dp_gain
            for k in range(m_os):
                f_sub[k] = f_sub[k] + mod_freq[nn] * mod_dp_gain
        freq_out[nn] = fm
        vctrl_rec[nn] = lf_x[nlf - 1]
        fll_state[nn] = 1.0 if engaged else 0.0
    return zi


class SSPLL(PLLBase):
    def __init__(self, cfg: SSPLLConfig):
        self.cfg = cfg

    # ------------------------------------------------------------- analyze
    def analyze(self, f: np.ndarray | None = None) -> AnalysisResult:
        c = self.cfg
        if f is None:
            f = default_grid(1e2, 1e9)
        n = c.n_mult
        s = c.sampler
        lf = LoopFilter(c.filt, 1.0 / c.fref)
        z = FreqResponse(f, lf.transimpedance(f))
        # exact discrete loop (SSPLLs run aggressive UGB/fref, the continuous
        # 1/s approximation misses the sampled-loop rolloff above UGB):
        # dq = K_q*phi_err, delivered over the gm pulse; the oscillator
        # integrates the control voltage, so the phase at the next sample is
        # ahead by 2π·Kvco·Tref times its MEAN over the period, Hq(z)*dq.
        # (Taking the voltage the period ends on instead read this preset's
        # UGB 30 % low: its ripple pole R2·C2 is about one period.)
        k_q = s.amp_v * s.gm * s.pulse_width            # charge per rad
        # A pulse that starts late (pulse_start_s) leaves less of its charge
        # in this period's mean and more in the state the next one starts
        # from: the same exact transfer with the start time in it.
        s.check_fits(1.0 / c.fref)
        hq = FreqResponse(f, lf.charge_mean_tf_z(f, s.pulse_width,
                                                 s.pulse_start_s()))   # V/C
        zinv = np.exp(-2j * np.pi * f / c.fref)
        acc = FreqResponse(f, zinv / (1.0 - zinv))
        # the tuning gain where the loop parks, as the CPPLL takes it: a
        # nonlinear law (nl1/nl2) changes this loop's gain as much as that one's
        v_op, kvco, kvco_notes = operating_kvco(c.osc, c.fout)
        gol = hq * acc * (k_q * TWOPI * kvco / c.fref)
        vco_int = FreqResponse.integrator(f, TWOPI * kvco)
        h = gol.feedback()
        err = 1.0 / (1.0 + gol)
        # the z-model is periodic in fref: loop-injected noise images beyond
        # fref/2 are physically attenuated by the vctrl zero-order hold; the
        # continuous VCO is NOT touched by the sampled model's image dips
        zoh = FreqResponse.zoh(f, c.fref)
        h_loop = h * zoh
        err_vco = FreqResponse(f, np.where(f < c.fref / 2, err.h, 1.0))

        paths = [
            NoisePath(reference_source(c),
                      h_loop * n),
            NoisePath(SampledKTC(name="sampler_ktc", unit="V^2/Hz",
                                 c_farad=s.c_samp, fs=c.fref,
                                 temp_k=s.temp_k),
                      h_loop * (1.0 / s.amp_v)),
            # the gm stage dumps ONE charge packet per reference cycle, so it
            # is a sampled source (2x alias factor), not a duty-cycled current
            NoisePath(SampledChargeNoise(name="gm", unit="C^2/Hz",
                                         i2=s.gm_i2(), tau=s.pulse_width,
                                         fs=c.fref),
                      h_loop * (1.0 / (s.amp_v * s.gm * s.pulse_width))),
            NoisePath(c.osc.phase_source("vco"), err_vco),
        ]
        # the filter resistors are on the same die as the sampler, so they
        # take the sampler's temperature rather than a default of their own.
        # One description for both domains (LoopFilter.resistor_*); R3 has a
        # path here because it has one there
        paths[-1:-1] = lf.resistor_paths(f, s.temp_k, vco_int * err_vco)
        if c.frac is not None:
            from ..core.noise import NoiseSource, ShapedQuantization
            d = c.frac.dtc
            paths.append(NoisePath(
                ShapedQuantization(name="dtc_quant", unit="rad^2/Hz",
                                   q=TWOPI * d.t_res * c.fout, fs=c.fref,
                                   order=0), h_loop))
            if d.jitter_rms_s > 0:
                paths.append(NoisePath(
                    NoiseSource(name="dtc_jitter", unit="rad^2/Hz",
                                level=2.0 * (TWOPI * c.fout * d.jitter_rms_s) ** 2
                                / c.fref), h_loop))
            eps, eps_notes = dtc_gain_error(c.frac)
            if eps != 0.0:
                # a DTC with no gain error cancels the DSM residue exactly:
                # an absent contribution is an absent key, not a row of zeros
                paths.append(NoisePath(
                    ShapedQuantization(name="dsm_residual", unit="rad^2/Hz",
                                       q=TWOPI * eps, fs=c.fref, order=0), h_loop))
        m = loop_metrics(gol, f_limit=c.fref / 2)
        bd = output_psd(paths, f)
        jit = rms_jitter_fs(f, bd["total"], c.fout, *c.int_band)
        # Reference spur: from the sampling clock's kickback, NOT the pedestal.
        # The pedestal shifts the held voltage and the gm converts that same
        # held voltage over the same window, so the loop parks where the gm
        # delivers zero charge -- zero charge is zero ripple.  See
        # SamplerConfig.kick_q_c.
        pd_a = SamplingPD(s, 1.0 / c.fref, np.random.default_rng(0), noise=False)
        zf = np.interp(np.log10(c.fref), np.log10(f), np.abs(z.h))
        i1 = pd_a.ripple_fundamental_a(1.0 / c.fref)
        beta = kvco * (i1 * zf) / c.fref
        spurs = {}
        if i1 > 0:
            spurs["ref_spur"] = float(20 * np.log10(beta / 2))
        spurs.update(pull_spur(c.osc, err_vco))
        if c.frac is not None:
            from ..core.dtcspurs import dtc_spur_table
            for off, dbc in dtc_spur_table(
                    c.frac,
                    dtc_t_target_of(self),
                    c.fref, c.fout, ntf=h, gain_eps=eps).items():
                spurs[f"frac_spur@{off:.0f}Hz"] = dbc
        notes = [f"PD gain referred to output phase: CP/LF noise not multiplied "
                 f"by N={n} (the SSPLL advantage)"] + pull_notes(c.osc) + osc_table_notes(c.osc, f)
        if c.frac is not None:
            notes.extend(eps_notes)
        from ..core.boundaries import conditionally_stable
        if conditionally_stable(m.n_crossings):
            notes.append(
                f"open loop crosses unity gain {m.n_crossings}x below "
                "fref/2: conditionally stable — phase margin at the first "
                "crossing does not describe the loop")
        if i1 == 0.0:
            notes.append(
                "no reference spur reported: the sampling pedestal produces a "
                "static phase offset, not ripple — the gm converts the held "
                "voltage over the same window the loop uses to cancel it, so "
                "in lock it delivers no charge.  Set SamplerConfig.kick_q_c "
                "and kick_delay_s to model the sampling clock's kickback, "
                "which is what actually makes this architecture's ref spur")
        return AnalysisResult(f=f, f0=c.fout, pn_breakdown=bd, loop=m,
                              jitter_fs=jit,
                              ipn_dbc=ipn_dbc(f, bd["total"], *c.int_band),
                              int_band=c.int_band, spurs_analytic=spurs,
                              ntfs={"gol": gol, "h": h, "err": err},
                              notes=notes + kvco_notes + tuning_notes(c.osc, v_op))

    # ------------------------------------------------------------ simulate
    def simulate(self, n_cycles: int, *, noise: bool = True, calibration: bool = True,
                 seed: int = 0, f_start_offset: float = 0.0,
                 fll_enable: bool = True,
                 supply_ripple: tuple[float, float] | None = None,
                 band_select: bool = True,
                 dtc_gain_init_error: float | None = None,
                 fine_oversample: int = 1,
                 mod_freq: np.ndarray | None = None,
                 mod_dp_gain: float = 1.0,
                 dtc_gain_drift: np.ndarray | None = None) -> SimResult:
        """fine_oversample: record M control-voltage samples per reference
        period instead of one, so the intra-period ripple that carries the
        reference spur is observable at all (at M=1 it sits exactly at the
        record's sampling rate and aliases to DC).
        mod_freq: two-point modulation trajectory [Hz] on the fref grid
        (pllsim.modulation).  Lowpass point: the sampling instant is shifted
        by the accumulated modulation phase (DTC path, Markulic-style);
        highpass point: direct VCO frequency push scaled by mod_dp_gain
        (1.0 = matched two-point)."""
        c = self.cfg
        c.sampler.check_fits(1.0 / c.fref)
        if c.frac is None or c.frac.dtc is None:
            reject_unusable("SSPLL", "needs a DTC (FracConfig with a dtc)",
                            dtc_gain_init_error=dtc_gain_init_error,
                            dtc_gain_drift=dtc_gain_drift)
        if mod_freq is None:
            reject_unusable("SSPLL", "scales the direct point of mod_freq, which is not given,",
                            mod_dp_gain=None if mod_dp_gain == 1.0 else mod_dp_gain)
        dtc_gain_init_error, dtc_gain_notes = dtc_start_gain_error(
            c.frac, dtc_gain_init_error, dtc_gain_drift)
        rng = np.random.default_rng(seed)
        tref = 1.0 / c.fref
        n = c.n_mult

        lf = LoopFilter(c.filt, tref)
        # the voltage the law actually needs for fout (CPPLL does the same):
        # the linear estimate starts a nonlinear law off frequency by
        # gain*v^2*nl1, and an even band bank by half a band step
        vlock = c.osc.v_for(c.fout)
        osc = Oscillator(c.osc, c.fref, rng, noise=noise)
        band_trace = run_band_select(osc, c, rng, noise, band_select)
        lf.reset((0.0 if band_trace is not None else vlock)
                 + f_start_offset / c.osc.gain)
        fll = FLLStateMachine(n, c.fref, window=c.fll_window,
                              f_engage=c.fll_engage, f_release=c.fll_release,
                              i_fll=c.fll_i) if fll_enable else None

        # fractional-N: EFM residue -> DTC shifts the sampling instant so the
        # reference edge always lands on a VCO zero crossing
        mash = dtc_cal = None
        if c.frac is not None:
            mash = c.frac.make_mash()
            if calibration:
                dtc_cal = c.frac.dtc_cal

        jit_ref = (synth_from_psd(
            reference_source(c).psd,
            c.fref, n_cycles, rng) / (TWOPI * c.fref)) if noise else np.zeros(n_cycles)

        osc_noise = osc.noise_steps(n_cycles) if noise else np.zeros(n_cycles)
        if noise:
            # the filter resistors, as the open-loop phase their noise
            # integrates to: the kernel takes it with the oscillator's own
            osc_noise = osc_noise + lf.resistor_phase(
                n_cycles, operating_kvco(c.osc, c.fout)[1], c.sampler.temp_k,
                np.random.default_rng([int(seed), RESISTOR_STREAM]))
        v_sup = supply_ripple_v(supply_ripple, n_cycles, tref)
        f_pull = pull_hz(c.osc, n_cycles, tref)

        phase_err = np.empty(n_cycles)
        freq_out = np.empty(n_cycles)
        vctrl_rec = np.empty(n_cycles)
        fll_state = np.empty(n_cycles)
        cal_trace = np.empty(n_cycles if dtc_cal is not None else 0)
        m_os = max(int(fine_oversample), 1)
        fine_rec = np.empty(n_cycles * m_os) if m_os > 1 else np.empty(0)
        # at most three draws per cycle (DTC jitter, kT/C, gm charge), from
        # a pool in the order the loop consumes them
        zn = rng.standard_normal(3 * n_cycles) if noise else np.zeros(0)
        dtc_args = dtc_kernel_args(c.frac.dtc if c.frac is not None else None)
        mash_args = mash_kernel_args(mash, c.frac)
        cal_args = cal_kernel_args(dtc_cal)
        cal_st = cal_args[2]
        args: tuple[Any, ...] = (
            n_cycles, tref, float(c.fout), 0.05 * c.osc.f0, int(osc.band),
            *osc_law_args(c.osc), float(c.osc.pushing_hz_v), v_sup, f_pull, osc_noise,
            jit_ref, bool(noise), zn,
            mod_freq is not None,
            np.asarray(mod_freq, dtype=float) if mod_freq is not None else np.zeros(0),
            float(mod_dp_gain),
            *mash_args, *dtc_args,
            float(dtc_gain_init_error), dtc_gain_drift is not None,
            (np.asarray(dtc_gain_drift, dtype=float) if dtc_gain_drift is not None
             else np.zeros(0)),
            *cal_args, cal_trace,
            *fll_kernel_args(fll),
            float(c.sampler.amp_v), float(c.sampler.pedestal_v),
            float(c.sampler.ktc_sigma_v), float(c.sampler.gm),
            float(c.sampler.pulse_width), float(c.sampler.charge_sigma()),
            float(c.sampler.kick_q_c), float(c.sampler.kick_delay_s),
            float(c.sampler.pulse_delay_s),
            lf.x, lf.ad, lf.b, lf._w, lf._v, lf._vinv, lf._vinv_b, lf.cm, lf._tmp,
            lf._xe, lf._xe0,
            m_os, fine_rec, np.empty(m_os), np.empty(4), np.empty(4), np.empty(m_os),
            np.empty(m_os),
            phase_err, freq_out, vctrl_rec, fll_state)
        sspll_kernel(*args)
        if dtc_cal is not None:
            dtc_cal.load_state(cal_st)
            dtc_cal.trace.extend(cal_trace[fll_state == 0.0].tolist())
        fine: np.ndarray | None = fine_rec if m_os > 1 else None

        t = np.arange(n_cycles) * tref
        lock = detect_lock(t, freq_out - c.fout, tol_hz=c.fout * 1e-5)
        sim = SimResult(fs=c.fref, f0=c.fout, t=t, phase_err_out=phase_err,
                        freq_out=freq_out, ctrl=vctrl_rec, lock_time_s=lock)
        sim.cal_traces["fll_engaged"] = fll_state
        if dtc_cal is not None:
            sim.cal_traces["dtc_gain"] = cal_trace
        spur_offsets = None
        if c.frac is not None:
            from ..core.dtcspurs import frac_spur_offsets
            spur_offsets = frac_spur_offsets(c.frac.frac, c.fref,
                                             fmin=8.0 * c.fref / n_cycles)
        if band_trace is not None:
            sim.cal_traces["band_select"] = band_trace
        if supply_ripple is not None and supply_ripple[1] < 0.45 * c.fref:
            spur_offsets = (spur_offsets or []) + [supply_ripple[1]]
        spur_offsets = add_pull_offset(spur_offsets, c.osc, c.fref)
        sim = postprocess(sim, int_band=c.int_band, spur_offsets=spur_offsets,
                          flicker_corner_hz=flicker_corner_hz(c),
                          ref_rise=reference_rise(c),
                          mod_freq=mod_freq)
        if noise:
            sim.notes.extend(osc_table_notes(c.osc, fs=c.fref, n=n_cycles))
        sim = tuning_sim_notes(sim, c.osc)
        sim.notes.extend(dtc_gain_notes)
        if fine is not None:
            return attach_fine(sim, fine, m_os, c.fref, c.int_band, spur_offsets)
        return no_fine_note(sim)
