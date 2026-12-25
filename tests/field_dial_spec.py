"""What every configuration field is declared to do when dialled one notch.

The data half of the dial audit (2026-12): ``tests/test_field_dial.py``
checks every line, and ``docs/gen_roadmap.py`` prints FINDINGS from here, so
the register in docs/roadmap.md cannot say something the test does not hold.

One row per field of each architecture's reference preset -- the same seven
presets docs/config-reference.md is generated from, which is the inventory.
A row says where the field can be read after one notch (``tests/field_dial``
defines the notch and the readers):

    D(path, A, S)            A: reader in analyze(), S: reader in simulate()
    when={...}               configuration the field needs before it acts;
                             without it the same notch must change nothing,
                             bit for bit (or be refused: unmet="refused")
    ctx={...}                run options the simulate() reader needs; with
                             the default run the record must not change
    why="code"               one domain does not read it, by design (WHY)
    finding="ID"             one domain does not read it and should, or
                             nothing reads it at all (FINDINGS)
    refused="text"           the configuration refuses the notch outright
    skip="code"              no notch exists from a form
    step="value"             this row's own notch, with the reason beside it

A reader given as None is checked as strictly as one that is named: that
output must stay bit-identical under the notch.  So a single-domain or
inert declaration goes red the day the other domain starts reading the
field -- including every ``finding`` row, which is how a fix is noticed.

The table was seeded by measurement and then read line by line: every
row where a domain is None carries the reason it was accepted, or the
finding it was filed under.  Nothing here changes library behaviour.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class D:
    path: str
    A: str | None = None
    S: str | None = None
    when: dict = field(default_factory=dict)
    ctx: dict = field(default_factory=dict)
    unmet: str = "same"            # "same" | "refused"
    why: str | None = None
    finding: str | None = None
    refused: str | None = None
    skip: str | None = None
    step: str | None = None        # an explicit notch, where the rule's is unreadable

    @property
    def kind(self) -> str:
        """passes | conditional | single-domain | refused | finding | skipped"""
        if self.skip:
            return "skipped"
        if self.refused:
            return "refused"
        if self.finding:
            return "finding"
        if self.when or self.ctx:
            return "conditional"
        if self.A is None or self.S is None:
            return "single-domain"
        return "passes"


# Why a domain legitimately does not read a field.
WHY = {
    "acq": "acquisition or calibration dynamics (FLL, FTL, LMS step and gear "
           "shift, tuning-loop gain): they set how the loop gets to lock, and "
           "analyze() describes the locked loop",
    "stimulus": "acts on a run-time stimulus analyze() has no input for: "
                "supply pushing needs simulate(supply_ripple=...)",
    "static": "a static offset: it moves the lock point, not a noise term or "
              "the loop gain",
    "recentred": "the ADPLL recentres its word on (fout - f0)/Kdco, so f0 "
                 "only shifts the recorded word",
    "no-error": "ILCM: analyze() reads the two tracking switches through "
                "the error each removes -- a free-running error for ftl, a "
                "detector offset for timing_cal -- and the reference preset "
                "has neither (osc.f0 = fout, ftl_det_offset_s = 0), so the "
                "toggle changes nothing there.  With the error present both "
                "move the spur: test_tracking_switches_are_read_through_"
                "their_error",
    "band": "picks or places a coarse band; Kvco is the same in every band, "
            "so the linear model does not change",
    "subtractive": "subtractive dither adds no noise term by construction "
                   "(issue #80); analyze() only reflects it in the integer-N "
                   "dead-zone note",
    "crosscheck": "only feeds the Adler lock-range cross-check note",
    "reengage": "the FLL re-engage threshold is consulted after a release, "
                "which a single acquisition never reaches; the hop tests "
                "exercise it",
    "structural": "switching mode needs the other mode's sub-config; both "
                  "modes ship as presets",
}

# arch label -> (reference preset, rows).  Order follows the forms.
SPEC: dict[str, tuple[str, list[D]]] = {
    # 52 fields
    "CPPLL": ("cppll_frac_38p4m_6g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", "notes", "run"),
        D("osc.gain", "total", "run"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", "total", "run"),
        D("osc.nl2", "total", "run"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.band_step_hz", None, "run",
          when={"osc.n_bands": "3", "osc.band_step_hz": "2e8", "osc.f0": "@-2e8"},
          why="band"),
        D("osc.n_bands", None, "run",
          when={"osc.band_step_hz": "2e8"},
          unmet="refused",
          why="band"),
        D("osc.v_min", "notes", "run"),
        D("osc.v_max", "notes", "run"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", "total", "run"),
        D("cp.icp", "total", "run"),
        D("cp.mismatch_pct", "spurs", "run"),
        D("cp.leakage_a", "spurs", "run"),
        D("cp.t_reset", "total", "run"),
        D("cp.noise_a2hz", "total", "run"),
        D("cp.flicker_corner", "total", "run"),
        D("cp.mismatch_slope_pct_v", "spurs", "run"),
        D("cp.leakage_slope_a_v", "spurs", "run"),
        D("cp.v_ref", "spurs", "run", when={"cp.mismatch_slope_pct_v": "5"}),
        D("cp.dead_zone_s", "spurs", "run"),
        D("cp.pfd_mode", "notes", "run", ctx={"f_start_offset": 1000000000.0}),
        D("cp.temp_k", "total", "run"),
        D("filt.c1", "total", "run"),
        D("filt.r2", "total", "run"),
        D("filt.c2", "total", "run"),
        D("filt.r3", "total", "run"),
        D("filt.c3", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("div_pn_dbchz", "total", "run"),
        D("div_pn_fc", "total", "run"),
        D("frac.mash_order", "spurs", "run"),
        D("frac.bits", "spurs", "run"),
        D("frac.dtc.t_res", "total", "run"),
        # one bit less (11) still covers the residue: analyze() moves by 1e-10 dB,
        # which is arithmetic, not the field.  10 bits is the first width that
        # clips, and both domains read that (spurs +27..+51 dB).
        D("frac.dtc.n_bits", "spurs", "run", step="10"),
        D("frac.dtc.inl_poly", "spurs", "run"),
        D("frac.dtc.inl_sin", "spurs", "run"),
        D("frac.dtc.jitter_rms_s", "total", "run"),
        D("frac.dtc.gain_error_residual", "total", "run",
          when={"frac.dtc_cal.mu": "0", "frac.dtc_cal.mu_final": "0"}),
        D("frac.dtc_cal.mu", None, "cal", why="acq"),
        D("frac.dtc_cal.gear_shift_n", None, "cal", why="acq"),
        D("frac.dtc_cal.mu_final", None, "cal",
          when={"frac.dtc_cal.gear_shift_n": "500"},
          why="acq"),
        D("ref_doubler_duty_err", "spurs", "run"),
        D("divider_retimed", "total", "run"),
        D("retime_jitter_rms_s", "total", "run", when={"divider_retimed": "true"}),
        D("int_band", "band", "post"),
    ]),
    # 49 fields
    "SSPLL": ("sspll_frac_19p2m_4p806g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", "notes", "run"),
        D("osc.gain", "total", "run"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", "total", "run"),
        D("osc.nl2", "total", "run"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.band_step_hz", None, "run",
          when={"osc.n_bands": "3", "osc.band_step_hz": "2e8", "osc.f0": "@-2e8"},
          why="band"),
        D("osc.n_bands", None, "run",
          when={"osc.band_step_hz": "2e8"},
          unmet="refused",
          why="band"),
        D("osc.v_min", "notes", "run"),
        D("osc.v_max", "notes", "run"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", "total", "run"),
        D("sampler.amp_v", "total", "run"),
        D("sampler.c_samp", "total", "run"),
        D("sampler.gm", "total", "run"),
        D("sampler.pulse_width", "total", "run"),
        D("sampler.pedestal_v", None, "run", why="static"),
        D("sampler.gm_noise_a2hz", "total", "run"),
        D("sampler.temp_k", "total", "run"),
        # the kickback lands first and the gm pulse after it, so a kickback
        # is also a later pulse: a loop delay, which every run has (#108).
        # Until then only the oversampled engine had it, and these two rows
        # said so: ctx={"fine_oversample": 8}
        D("sampler.kick_q_c", "spurs", "run"),
        D("sampler.kick_delay_s", "spurs", "run",
          when={"sampler.kick_q_c": "1e-15"}),
        D("sampler.pulse_delay_s", "total", "run"),
        D("filt.c1", "total", "run"),
        D("filt.r2", "total", "run"),
        D("filt.c2", "total", "run"),
        D("filt.r3", "total", "run"),
        D("filt.c3", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("fll_i", None, "run", why="acq"),
        D("fll_window", None, "run", why="acq"),
        D("fll_engage", None, None, why="reengage"),
        D("fll_release", None, "run", why="acq"),
        D("frac.mash_order", refused="fractional SSPLL uses a 1st-order EFM: its"),
        D("frac.bits", "spurs", "run"),
        D("frac.dtc.t_res", "total", "run"),
        D("frac.dtc.n_bits", "spurs", "run"),
        D("frac.dtc.inl_poly", "spurs", "run"),
        D("frac.dtc.inl_sin", "spurs", "run"),
        D("frac.dtc.jitter_rms_s", "total", "run"),
        D("frac.dtc.gain_error_residual", "total", "run",
          when={"frac.dtc_cal.mu": "0", "frac.dtc_cal.mu_final": "0"}),
        D("frac.dtc_cal.mu", None, "run", why="acq"),
        D("frac.dtc_cal.gear_shift_n", None, "run", why="acq"),
        D("frac.dtc_cal.mu_final", None, "run",
          when={"frac.dtc_cal.gear_shift_n": "500"},
          why="acq"),
        D("int_band", "band", "post"),
    ]),
    # 51 fields
    "SPLL": ("spll_frac_52m_6p253g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", "notes", "run"),
        D("osc.gain", "total", "run"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", "total", "run"),
        D("osc.nl2", "total", "run"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.band_step_hz", None, "run",
          when={"osc.n_bands": "3", "osc.band_step_hz": "2e8", "osc.f0": "@-2e8"},
          why="band"),
        D("osc.n_bands", None, "run",
          when={"osc.band_step_hz": "2e8"},
          unmet="refused",
          why="band"),
        D("osc.v_min", "notes", "run"),
        D("osc.v_max", "notes", "run"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", "total", "run"),
        D("sampler.amp_v", "total", "run"),
        D("sampler.c_samp", "total", "run"),
        D("sampler.gm", "total", "run"),
        D("sampler.pulse_width", "total", "run"),
        D("sampler.pedestal_v", None, "run", why="static"),
        D("sampler.gm_noise_a2hz", "total", "run"),
        D("sampler.temp_k", "total", "run"),
        # the kickback lands first and the gm pulse after it, so a kickback
        # is also a later pulse: a loop delay, which every run has (#108).
        # Until then only the oversampled engine had it, and these two rows
        # said so: ctx={"fine_oversample": 8}
        D("sampler.kick_q_c", "spurs", "run"),
        D("sampler.kick_delay_s", "spurs", "run",
          when={"sampler.kick_q_c": "1e-15"}),
        D("sampler.pulse_delay_s", "total", "run"),
        D("filt.c1", "total", "run"),
        D("filt.r2", "total", "run"),
        D("filt.c2", "total", "run"),
        D("filt.r3", "total", "run"),
        D("filt.c3", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("div_pn_dbchz", "total", "run"),
        D("div_pn_fc", "total", "run"),
        D("fll_i", None, "run", why="acq"),
        D("fll_window", None, "run", why="acq"),
        D("fll_engage", None, None, why="reengage"),
        D("fll_release", None, "run", why="acq"),
        D("frac.mash_order", refused="fractional SPLL uses a 1st-order EFM: its"),
        D("frac.bits", "spurs", "run"),
        D("frac.dtc.t_res", "total", "run"),
        D("frac.dtc.n_bits", "spurs", "run"),
        D("frac.dtc.inl_poly", "spurs", "run"),
        D("frac.dtc.inl_sin", "spurs", "run"),
        D("frac.dtc.jitter_rms_s", "total", "run"),
        D("frac.dtc.gain_error_residual", "total", "run",
          when={"frac.dtc_cal.mu": "0", "frac.dtc_cal.mu_final": "0"}),
        D("frac.dtc_cal.mu", None, "run", why="acq"),
        D("frac.dtc_cal.gear_shift_n", None, "run", why="acq"),
        D("frac.dtc_cal.mu_final", None, "run",
          when={"frac.dtc_cal.gear_shift_n": "500"},
          why="acq"),
        D("int_band", "band", "post"),
    ]),
    # 37 fields
    "ADPLL:tdc": ("adpll_100m_10p05g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", None, "run", why="recentred"),
        D("osc.gain", "total", "run"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", refused="ADPLL does not model DCO nonlinearity:"),
        D("osc.nl2", refused="ADPLL does not model DCO nonlinearity:"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.v_min", "notes", "run"),
        D("osc.v_max", "notes", "run"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", refused="OscConfig.pn_table is not supported on the ADPLL"),
        D("dlf.alpha", "total", "run"),
        D("dlf.rho", "total", "run"),
        D("dlf.iir_lambdas", "total", "run"),
        D("mode", skip="structural"),
        D("tdc.t_res", "total", "run"),
        D("tdc.n_bits", "notes", "run"),
        D("tdc.inl_sin", "spurs", "run"),
        D("tdc.jitter_rms_s", "total", "run"),
        D("tdc.gain_error", "spurs", "run"),
        D("tdc.dither_lsb", None, "run", why="subtractive"),
        D("tdc.dither_gain_error", "total", "run", when={"tdc.dither_lsb": "20"}, unmet="refused"),
        D("dco_dither_order", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("kdco_est_error", "total", "run"),
        D("div_pn_dbchz", refused="tdc mode has no feedback divider (the TDC"),
        D("div_pn_fc", refused="tdc mode has no feedback divider (the TDC"),
        D("int_band", "band", "post"),
    ]),
    # 41 fields
    "ADPLL:dtc_bbpd": ("adpll_bb_100m_10p05g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", None, "run", why="recentred"),
        D("osc.gain", "total", "run"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", refused="ADPLL does not model DCO nonlinearity:"),
        D("osc.nl2", refused="ADPLL does not model DCO nonlinearity:"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.v_min", "notes", "run"),
        D("osc.v_max", "notes", "run"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", refused="OscConfig.pn_table is not supported on the ADPLL"),
        D("dlf.alpha", "total", "run"),
        D("dlf.rho", "total", "run"),
        D("dlf.iir_lambdas", "total", "run"),
        D("mode", skip="structural"),
        D("dco_dither_order", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("kdco_est_error", refused="kdco_est_error applies to the counter/TDC"),
        D("frac.mash_order", "spurs", "run"),
        D("frac.bits", "spurs", "run"),
        D("frac.dtc.t_res", "total", "run"),
        # as on the CPPLL, but this DTC first clips at 8 bits (spurs +47..+72 dB)
        D("frac.dtc.n_bits", "spurs", "run", step="8"),
        D("frac.dtc.inl_poly", "spurs", "run"),
        D("frac.dtc.inl_sin", "spurs", "run"),
        D("frac.dtc.jitter_rms_s", "total", "run"),
        D("frac.dtc.gain_error_residual", "total", "run",
          when={"frac.dtc_cal.mu": "0", "frac.dtc_cal.mu_final": "0"}),
        D("frac.dtc_cal.mu", None, "run", why="acq"),
        D("frac.dtc_cal.gear_shift_n", None, "run", why="acq"),
        D("frac.dtc_cal.mu_final", None, "run",
          when={"frac.dtc_cal.gear_shift_n": "500"},
          why="acq"),
        D("bb_jitter_rms_s", "total", "run"),
        D("bb_meta_window_s", "total", "run"),
        D("div_pn_dbchz", "total", "run"),
        D("div_pn_fc", "total", "run"),
        D("int_band", "band", "post"),
    ]),
    # 30 fields
    "ILCM": ("ilcm_250m_12g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", "notes", "run"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.nl2", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.v_min", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.v_max", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", "total", "run"),
        D("beta", "total", "run"),
        D("q_tank", "notes", None, why="crosscheck"),
        D("i_ratio", "notes", None, why="crosscheck"),
        D("inj_jitter_rms_s", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("ftl", None, "run", why="no-error"),
        D("ftl_f_lsb", None, "run", why="acq"),
        D("ftl_mu", None, "run", why="acq"),
        D("ftl_det_offset_s", "spurs", "run"),
        D("timing_cal", None, "run", why="no-error"),
        D("timing_cal_step_s", None, "run",
          when={"timing_cal": "true", "ftl_det_offset_s": "2e-12"},
          why="acq"),
        D("int_band", "band", "post"),
    ]),
    # 22 fields
    "MDLL": ("mdll_150m_2p4g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", "notes", "run"),
        D("osc.gain", None, "run", why="acq"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", refused="MDLL does not model DCO nonlinearity:"),
        D("osc.nl2", refused="MDLL does not model DCO nonlinearity:"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.v_min", "notes", "run"),
        D("osc.v_max", "notes", "run"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("osc.pn_table", "total", "run"),
        D("mux_jitter_rms_s", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("ref_pn_slope", "total", "run"),
        D("tune_ki_lsb", None, "run", why="acq"),
        D("int_band", "band", "post"),
    ]),
}


# ------------------------------------------------- the other inventories
# simulate() options, per engine.  Each engine's signature is the inventory
# (test_every_run_option_is_declared).  Value: ("moves",) | ("moves", when,
# ctx) | ("moves", when, ctx, "refused") | ("refused", text) | ("same",
# why-or-finding).  The reader is the run record; an unmet ``when`` must
# leave it bit-identical, and a missing companion option (``ctx``) must
# either do the same or, with the fourth element, be refused.
OPTION_NOTCH = {
    "noise": False, "calibration": False, "seed": 2, "f_start_offset": 2e6,
    "f_free_error": 2e6, "dtc_gain_init_error": 0.05,
    "supply_ripple": (0.05, 1e6), "band_select": False, "fine_oversample": 8,
    "fll_enable": False, "mod_freq": "const:1e5", "mod_dp_gain": 0.9,
    "dtc_gain_drift": "ramp:0.03",
}
OPTION_OBJECTS = {"kdco_cal", "tdc_cal"}     # calibrator objects: own tests
_PUSH = {"osc.pushing_hz_v": "1e6"}
_BANK = {"osc.n_bands": "3", "osc.band_step_hz": "2e8", "osc.f0": "@-2e8"}
_MOD = {"mod_freq": "const:1e5"}
RUN_OPTIONS: dict[str, dict[str, tuple]] = {
    "CPPLL": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_start_offset": ("moves",), "dtc_gain_init_error": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}), "band_select": ("moves", _BANK, {}),
        "fine_oversample": ("moves",), "dtc_gain_drift": ("moves",),
    },
    "SSPLL": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_start_offset": ("moves",), "fll_enable": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}), "band_select": ("moves", _BANK, {}),
        "dtc_gain_init_error": ("moves",), "fine_oversample": ("moves",),
        "mod_freq": ("moves",), "mod_dp_gain": ("moves", {}, _MOD, "refused"),
        "dtc_gain_drift": ("moves",),
    },
    "SPLL": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_start_offset": ("moves",), "fll_enable": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}), "band_select": ("moves", _BANK, {}),
        "dtc_gain_init_error": ("moves",), "fine_oversample": ("moves",),
        "dtc_gain_drift": ("moves",),
    },
    "ADPLL:tdc": {
        "noise": ("moves",), "seed": ("moves",), "f_start_offset": ("moves",),
        "calibration": ("same", "needs a kdco_cal / tdc_cal object; none by default"),
        "dtc_gain_init_error": ("refused", "dtc_gain_init_error"),
        "supply_ripple": ("moves", _PUSH, {}),
        "mod_freq": ("moves",), "mod_dp_gain": ("moves", {}, _MOD, "refused"),
        "dtc_gain_drift": ("refused", "dtc_gain_drift"),
    },
    "ADPLL:dtc_bbpd": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_start_offset": ("moves",), "dtc_gain_init_error": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}),
        "mod_freq": ("refused", "mod_freq"), "mod_dp_gain": ("refused", "mod_dp_gain"),
        "dtc_gain_drift": ("moves",),
    },
    "ILCM": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_free_error": ("moves",), "fine_oversample": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}),
    },
    "MDLL": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_free_error": ("moves",), "fine_oversample": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}),
    },
}
# The DTC options on the integer-N presets, which have no DTC: refused, as
# the TDC-mode ADPLL always refused them (accepted and ignored until 2026-12).
OPTIONS_REFUSED_ON_INTEGER_N = {
    "cppll_19p2m_4p8g": ("dtc_gain_init_error", "dtc_gain_drift"),
    "sspll_19p2m_4p8g": ("dtc_gain_init_error", "dtc_gain_drift"),
    "spll_100m_8g": ("dtc_gain_init_error", "dtc_gain_drift"),
}

# Corner axes (pllsim.corners.Corner), read in corner_report()'s row.  The
# notch is the SS corner's own deviation where 10 % would be arbitrary.
CORNER_NOTCH = {"kvco": 1.1, "f0": 0.97, "icp": 1.1, "res": 1.1, "cap": 1.1,
                "gm": 1.1, "tdelay": 1.1, "pn_db": 1.0, "ref_pn_db": 1.0,
                "temp_c": 125.0, "vdd": 0.9, "vdd_nominal_v": 1.1}
_ANALOG = {"CPPLL", "SSPLL", "SPLL"}
_ALL = {"CPPLL", "SSPLL", "SPLL", "ADPLL:tdc", "ADPLL:dtc_bbpd", "ILCM", "MDLL"}
# axis -> (architectures whose report row moves, {arch: why-or-finding
# for the rest}).  "n/a" = that architecture has no such component.
CORNER_AXES: dict[str, tuple[set, dict]] = {
    # on the ILCM the axis scales an osc.gain nothing reads: no figure moves,
    # and the row says so (corner_notes) -- that statement is what moves
    "kvco": (_ALL - {"MDLL"}, {"MDLL": "acq"}),
    "f0": (_ANALOG | {"ILCM", "MDLL"},
           {"ADPLL:tdc": "recentred", "ADPLL:dtc_bbpd": "recentred"}),
    "icp": ({"CPPLL"}, dict.fromkeys(_ALL - {"CPPLL"}, "n/a")),
    "res": (_ANALOG, dict.fromkeys(_ALL - _ANALOG, "n/a")),
    "cap": (_ANALOG, dict.fromkeys(_ALL - _ANALOG, "n/a")),
    "gm": ({"SSPLL", "SPLL"}, dict.fromkeys(_ALL - {"SSPLL", "SPLL"}, "n/a")),
    "tdelay": (_ALL - {"ILCM", "MDLL"}, {"ILCM": "n/a", "MDLL": "n/a"}),
    "pn_db": (_ALL, {}),
    "ref_pn_db": (_ALL, {}),
    "temp_c": (_ANALOG, {"ADPLL:tdc": "n/a", "ADPLL:dtc_bbpd": "n/a",
                         "ILCM": "n/a", "MDLL": "n/a"}),
    # the supply moves no number in a stock report (no preset sets pushing);
    # what moves is the row's statement of that, corner_notes
    "vdd": (_ALL, {}),
    "vdd_nominal_v": (_ALL, {}),
}
# An axis that acts only beside another: without the partner the row must
# stay identical.  A nominal in volts is a deviation in volts only once the
# relative supply is off 1.
CORNER_WHEN: dict[str, dict] = {"vdd_nominal_v": {"vdd": 0.9}}

# Fields an architecture's config declares unused (Config.unused_fields):
# the forms do not show them, a config file that carries them still loads,
# an explicit edit is refused.  Each is dialled past the form here, the way
# an old file sets it:
#   None      one notch leaves analyze() and simulate() bit-identical
#   "text"    the notch is refused by the config, with this message
# arch -> {path: None | refusal}.  Until 2026-12 the None rows were finding
# INERT (shown in three forms, read by nothing) and the bank rows were
# ordinary refusals.
UNUSED: dict[str, dict[str, str | None]] = {
    "CPPLL": {}, "SSPLL": {}, "SPLL": {},
    "ADPLL:tdc": {"osc.n_bands": "OscConfig band_step_hz must be positive",
                  "osc.band_step_hz": None,
                  "bb_jitter_rms_s": None, "bb_meta_window_s": None},
    "ADPLL:dtc_bbpd": {"osc.n_bands": "OscConfig band_step_hz must be positive",
                       "osc.band_step_hz": None},
    "ILCM": {"osc.gain": None,
             "osc.n_bands": "OscConfig band_step_hz must be positive",
             "osc.band_step_hz": None},
    "MDLL": {"osc.n_bands": "OscConfig band_step_hz must be positive",
             "osc.band_step_hz": None},
}

# Dataclass fields a preset's config tree has that no form, JSON file or
# --set can reach, other than the declared-unused ones above: path -> kind.
# Pinned so a new one shows up as a failure; the reasons a reader sees are
# guiutil._OFF_FORM's, printed per architecture in docs/config-reference.md.
NOT_IN_FORMS = {
    "frac.frac": "derived",
    "frac": "sub-config",
    "tdc": "sub-config",
    "lock_detect": "object",
    "frac.dtc_lut_cal": "object",
}

# ------------------------------------------------------------- refusals
# A refusal is a claim about the engine, and gets checked like one.  The
# audit first took the 18 refusals at their word, and one was false: the
# ILCM refused osc.pushing_hz_v as "would have no effect" while its kernel
# applied it.  Each refusal below was re-checked on 2026-12-06 by assigning
# the field past __post_init__ and running both domains:
#   "no-effect"  the message says the field would be ignored: both domains
#                must stay bit-identical past the check
#   "acts"       the message says the engine would compute something wrong:
#                the run must change past the check (what it changes to is
#                in the comment; the refusal exists because it is wrong)
#   "nowhere"    the message says the model has no place for the value at
#                all: past the constructor, analyze() and simulate() must
#                each refuse it too, with the same message.  (Added for
#                osc.pn_table on the ADPLL, 2026-12-24: without the two
#                guards simulate() ran on the table while analyze() stopped
#                inside leeson() -- one domain on a different oscillator.)
# arch -> [(assignments made past validation, claim)]
_PN_TABLE = {"osc.pn_table": ((1e4, -80.0), (1e5, -105.0), (1e6, -127.0), (1e7, -147.0), (1e8, -155.0))}
REFUSAL_CLAIMS: dict[str, list[tuple[dict, str]]] = {
    "SSPLL": [
        # 136 -> 3177 fs: the MASH-2 residue spans 2 UI, the DTC 1.23 UI;
        # a 2.46 UI DTC brings it back to 138 fs, as the message says
        ({"frac.mash_order": 2}, "acts"),
    ],
    "SPLL": [
        # 244 -> 3118 fs, and a 3.2 or 6.4 UI DTC does not help: here it is
        # the "bipolar target mapping" half of the message that matters
        ({"frac.mash_order": 2}, "acts"),
    ],
    "ADPLL:tdc": [
        ({"div_pn_dbchz": -150.0, "div_pn_fc": 1e5}, "no-effect"),
        # per-volt coefficients on a word of 2515 LSB.  nl2 = 1e-3 diverges:
        # 4e44 fs with compiled kernels, ValueError (NaN to int) interpreted --
        # which is how CI's sweep job runs, and how this claim first failed
        # there.  A claim has to hold in both modes, so it uses a value that
        # acts without diverging (106 -> 105 fs).
        ({"osc.nl1": 1e-4}, "acts"),
        ({"osc.nl2": 1e-9}, "acts"),
        # the message said "never acted on" until 2026-12: the word moved
        # 2515 -> 12515 LSB to pull in from band 0
        ({"osc.n_bands": 3, "osc.band_step_hz": 2e8}, "acts"),
        (_PN_TABLE, "nowhere"),
    ],
    "ADPLL:dtc_bbpd": [
        ({"kdco_est_error": 0.1}, "no-effect"),
        ({"osc.nl1": 1e-5}, "acts"),                  # never locks, 377 kHz off
        ({"osc.nl2": 1e-9}, "acts"),
        ({"osc.n_bands": 3, "osc.band_step_hz": 2e8}, "acts"),   # 188 MHz off
        (_PN_TABLE, "nowhere"),
    ],
    "ILCM": [
        ({"osc.nl1": 0.1}, "no-effect"),
        ({"osc.nl2": 0.05}, "no-effect"),
        ({"osc.v_min": 0.01}, "no-effect"),
        ({"osc.v_max": -0.01}, "no-effect"),
        ({"osc.n_bands": 3, "osc.band_step_hz": 2e8}, "no-effect"),
    ],
    "MDLL": [
        ({"osc.nl1": 0.5}, "acts"),                   # 281 fs -> 21 ns
        ({"osc.nl2": 0.05}, "acts"),
        ({"osc.n_bands": 3, "osc.band_step_hz": 2e8}, "acts"),   # 125 MHz off
    ],
}


# ---------------------------------------------------------------- findings
# Which downstream repositories carry a copy of each library file.  Read
# from their trees on 2026-12-05: polar_tx@48b7f41 (src/polartx/vendor/pllsim,
# every file at pll_simulator 3d8611f; its adpll.py is an extended copy and
# its arch/frac.py is FracConfig lifted out of cppll.py), d2d_link@5e9fae5
# and Halo_Serdes main (vendor/pllsim/jitter.py and colored.py only).
# mmw60_trx@442fabd vendors no pllsim code: it reads clock-profile files.
# fmcw_radar gets pllsim through polar_tx's copy.
_POLAR = "polar_tx (and fmcw_radar through it)"
VENDORED_BY = {
    "src/pllsim/arch/adpll.py": [_POLAR],
    "src/pllsim/arch/base.py": [_POLAR],
    "src/pllsim/blocks/dtc.py": [_POLAR],
    "src/pllsim/blocks/loopfilter.py": [_POLAR],
    "src/pllsim/blocks/oscillator.py": [_POLAR],
    "src/pllsim/blocks/tdc.py": [_POLAR],
    "src/pllsim/calibration/gain_cal.py": [_POLAR],
    "src/pllsim/calibration/lms.py": [_POLAR],
    "src/pllsim/core/boundaries.py": [_POLAR],
    "src/pllsim/core/colored.py": [_POLAR, "d2d_link", "Halo_Serdes"],
    "src/pllsim/core/deltasigma.py": [_POLAR],
    "src/pllsim/core/dtcspurs.py": [_POLAR],
    "src/pllsim/core/engine.py": [_POLAR],
    "src/pllsim/core/freqresp.py": [_POLAR],
    "src/pllsim/core/jit.py": [_POLAR],
    "src/pllsim/core/jitter.py": [_POLAR, "d2d_link", "Halo_Serdes"],
    "src/pllsim/core/noise.py": [_POLAR],
    "src/pllsim/core/results.py": [_POLAR],
    "src/pllsim/core/spectrum.py": [_POLAR],
    "src/pllsim/core/tdcspurs.py": [_POLAR],
    "src/pllsim/modulation.py": [_POLAR],
    "src/pllsim/synth.py": [_POLAR],
}


@dataclass(frozen=True)
class Finding:
    id: str
    kind: str          # single-domain | never-read | ignored | wrong-quiet |
                       # crash | test-hole | inventory
    title: str
    evidence: str      # configuration and numbers
    repro: str         # a command that shows it
    impact: str
    files: tuple[str, ...]
    pinned_by: str     # the check in tests/test_field_dial.py that holds it

    @property
    def vendored(self) -> str:
        who: list[str] = []
        for f in self.files:
            for d in VENDORED_BY.get(f, []):
                if d not in who:
                    who.append(d)
        return ", ".join(who) if who else "not vendored"


_PY = "python -c \"from pllsim.guiutil import make_pll as m; "
_VCO_ONLY = ("{'sampler.temp_k':'1e-9','sampler.gm_noise_a2hz':'1e-60',"
             "'ref_pn_dbchz':'-300'}")
# SSREC, VHOLD and FINEDIV stood here from 2026-12-22 until issue #96 closed
# them the same month: the three analog kernels now advance the phase on the
# period mean of the control voltage, on one frequency for the loop and the
# record alike.  What each was, and the checks that keep it gone, are in
# tests/test_field_dial.py (test_sspll_record_is_the_phase_at_the_sampling_
# instant, test_engines_integrate_the_control_voltage, test_fine_run_is_the_
# same_loop) and tests/test_vco_integrates.py.  FINEINTERP is what was left
# under FINEDIV once it was gone.
FINDINGS: list[Finding] = [
    Finding(
        "FINEINTERP", "wrong-quiet",
        "between reference edges the fine record interpolates the oscillator's own noise",
        "The oscillator's phase noise is drawn once per reference period and, "
        "with fine_oversample = M, laid across the M sub-steps in equal "
        "parts.  A straight line between two edges has none of the random "
        "walk in between, so the fine record's spectrum of that noise is the "
        "continuous one times sinc^2(f/fref).  Oscillator only, "
        "sspll_19p2m_4p8g, 300k cycles, seed 1, M = 8, record over analyze(): "
        "-0.34 / -0.88 / -2.39 dB at fref/8, fref/4 and 0.4 fref (sinc^2: "
        "-0.22 / -0.91 / -2.42), then -13.2 / -18.2 / -20.7 dB at 1.5 / 2.5 / "
        "3.5 fref (-13.5 / -17.9 / -20.8); cppll_19p2m_4p8g the same within "
        "0.4 dB.  The reference-rate record of the same runs reads +0.18 / "
        "+0.92 / +2.32 dB at the first three -- 1/sinc^2, the aliasing a "
        "phase sampled once per edge really has -- so the two records sit "
        "either side of the model and neither is wrong about the edges.  In "
        "jitter, oscillator only, 200k cycles, mean of three seeds, M = 4 "
        "over M = 1: 0.974 (CPPLL, 73.2 against 75.2 fs), 0.952 (SSPLL, 59.3 "
        "against 62.3), 0.988 (SPLL); filter resistors only 0.981 / 0.959 / "
        "1.001.  Stock presets, 100k cycles, seed 2: 260.0 -> 260.5 fs, "
        "166.8 -> 163.5, 205.9 -> 207.1.  The loop itself is untouched: the "
        "cycle-rate records of an M = 1 and an M = 8 run of one seed differ "
        "by under 0.2 fs rms.",
        _PY + "p=lambda: m('sspll_19p2m_4p8g'," + _VCO_ONLY + "); "
        "print(p().analyze().jitter_fs, p().simulate(200000,seed=1).jitter_fs, "
        "p().simulate(200000,seed=1,fine_oversample=4).jitter_fs)\"",
        "jitter_fs from a fine_oversample run reads the oscillator's and the "
        "filter resistors' share 1-5 % low, and a stock total up to 2 % low, "
        "although the band it integrates is M times wider; the note attached "
        "says only that ripple is included.  Spur readings are lines and are "
        "not affected.  A Brownian bridge added to the fine record between "
        "edges (it is zero at every edge, so no kernel changes) would supply "
        "the missing part; not done here.",
        ("src/pllsim/arch/cppll.py", "src/pllsim/arch/spll.py",
         "src/pllsim/arch/sspll.py", "src/pllsim/arch/base.py"),
        "test_fine_record_interpolates_the_oscillator_between_edges"),
    Finding(
        "ILCMWRAP", "wrong-quiet",
        "the ILCM wraps its phase about the ideal grid, not about the injection it follows",
        "The injection realigns the oscillator toward the nearest edge, and "
        "the kernel finds that edge by wrapping the phase error at +/-pi.  "
        "It wraps the error against the ideal N*fref grid; the pulse arrives "
        "where the reference is, which is that grid plus the reference's own "
        "wander.  While the wander referred to the output stays under pi the "
        "two are the same thing.  Past it the oscillator -- correctly "
        "following the reference -- is half a turn from the ideal grid, "
        "every cycle is counted as a slip and the record is thrown a turn "
        "back.  ilcm_250m_12g, a made-up reference at -165 dBc/Hz rising 30 "
        "dB/dec below fref/64, 60k cycles, seed 1: the record peaks at 3.41 "
        "rad, 3038 slips are counted and the spectrum from four resolution "
        "bins to the corner reads 12.2 dB over analyze().  The same source 3 "
        "dB quieter peaks at 2.55 rad: no slip, +0.6 dB.  With the wrap "
        "taken about the injection instead (tried in a scratch copy, not "
        "merged) the first case reads 0 slips and +0.6 dB and the second is "
        "unchanged.  Found while checking ref_pn_slope (issue #97); the "
        "slope only makes the wander easy to produce -- a loud enough 10 "
        "dB/dec reference, or any slow reference phase excursion beyond "
        "half an output period (42 ps at 12 GHz), does the same.",
        _PY + "p=lambda fl: m('ilcm_250m_12g',{'ref_pn_dbchz':fl,"
        "'ref_pn_fc':'3906250','ref_pn_slope':'30'}).simulate(60000,seed=1); "
        "print(p('-165').extra['slips'], p('-168').extra['slips'])\"",
        "An ILCM run whose reference wanders more than half an output period "
        "over the record reports thousands of cycle slips and a noise floor "
        "10-17 dB too high, with nothing to say the loop was in fact locked. "
        " No stock preset or realistic crystal reaches it in a record of "
        "ordinary length (10 M cycles of a -160 dBc/Hz, 2 kHz, 30 dB/dec "
        "source wander about 2 mrad, by the integral of its PSD); long drift runs and loud references "
        "do.  The fix is two lines but moves every ILCM record in the last "
        "bit (110.81044331324433 -> 110.8104433132443 fs on the stock "
        "preset), so it is its own change.",
        ("src/pllsim/arch/ilcm.py",),
        "test_ilcm_wraps_about_the_grid_not_the_injection"),
]
FINDING_IDS = {f.id for f in FINDINGS}


def rows():
    for arch, (preset, ds) in SPEC.items():
        for d in ds:
            yield arch, preset, d


def summary() -> dict[str, int]:
    """Counts of the form fields by outcome.  "unused" is beside them, not
    among them: the fields an architecture declares unused are on no form."""
    out = {"fields": 0, "passes": 0, "conditional": 0, "single-domain": 0,
           "refused": 0, "finding": 0, "skipped": 0}
    for _a, _p, d in rows():
        out["fields"] += 1
        out[d.kind] += 1
    out["unused"] = sum(len(v) for v in UNUSED.values())
    return out
