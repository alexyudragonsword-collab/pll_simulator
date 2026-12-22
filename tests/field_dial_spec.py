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
        D("sampler.amp_v", "total", "run"),
        D("sampler.c_samp", "total", "run"),
        D("sampler.gm", "total", "run"),
        D("sampler.pulse_width", "total", "run"),
        D("sampler.pedestal_v", None, "run", why="static"),
        D("sampler.gm_noise_a2hz", "total", "run"),
        D("sampler.temp_k", "total", "run"),
        D("sampler.kick_q_c", "spurs", "run", ctx={"fine_oversample": 8}),
        D("sampler.kick_delay_s", "spurs", "run",
          when={"sampler.kick_q_c": "1e-15"},
          ctx={"fine_oversample": 8}),
        D("filt.c1", "total", "run"),
        D("filt.r2", "total", "run"),
        D("filt.c2", "total", "run"),
        D("filt.r3", "total", "run"),
        D("filt.c3", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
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
        D("sampler.amp_v", "total", "run"),
        D("sampler.c_samp", "total", "run"),
        D("sampler.gm", "total", "run"),
        D("sampler.pulse_width", "total", "run"),
        D("sampler.pedestal_v", None, "run", why="static"),
        D("sampler.gm_noise_a2hz", "total", "run"),
        D("sampler.temp_k", "total", "run"),
        D("sampler.kick_q_c", "spurs", "run", ctx={"fine_oversample": 8}),
        D("sampler.kick_delay_s", "spurs", "run",
          when={"sampler.kick_q_c": "1e-15"},
          ctx={"fine_oversample": 8}),
        D("filt.c1", "total", "run"),
        D("filt.r2", "total", "run"),
        D("filt.c2", "total", "run"),
        D("filt.r3", "total", "run"),
        D("filt.c3", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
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
        D("dlf.alpha", "total", "run"),
        D("dlf.rho", "total", "run"),
        D("dlf.iir_lambdas", "total", "run"),
        D("mode", skip="structural"),
        D("dco_dither_order", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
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
        D("beta", "total", "run"),
        D("q_tank", "notes", None, why="crosscheck"),
        D("i_ratio", "notes", None, why="crosscheck"),
        D("inj_jitter_rms_s", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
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
        D("mux_jitter_rms_s", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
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
# arch -> [(assignments made past validation, claim)]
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
    ],
    "ADPLL:dtc_bbpd": [
        ({"kdco_est_error": 0.1}, "no-effect"),
        ({"osc.nl1": 1e-5}, "acts"),                  # never locks, 377 kHz off
        ({"osc.nl2": 1e-9}, "acts"),
        ({"osc.n_bands": 3, "osc.band_step_hz": 2e8}, "acts"),   # 188 MHz off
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
FINDINGS: list[Finding] = [
    Finding(
        "SSREC", "wrong-quiet",
        "the SSPLL engine records a phase that is not the output phase at any instant",
        "The kernel advances the phase the sampler sees with the frequency it "
        "held through the cycle, samples, updates the frequency, and then "
        "advances the *recorded* phase with the new frequency and the same "
        "oscillator increment: record[n] = sampled phase[n] + 2 pi (f[n] - "
        "fout) Tref, the phase one period ahead without that period's noise.  "
        "For a source entering at the detector that is a one-cycle shift and "
        "costs nothing; for phase appearing at the VCO it subtracts, below the "
        "loop bandwidth, a fraction 2 pi f_ugb / fref of it -- 0.284 on "
        "sspll_19p2m_4p8g, i.e. -2.90 dB.  Measured there with only the "
        "oscillator left on (200k cycles, seed 1): record -2.95 dB against "
        "analyze() from f_ugb/10 to f_ugb/2, 57.0 fs against 74.3 fs in one "
        "band; the phase at the sampling instant, rebuilt from the same run's "
        "own outputs (phase_err_out - 2 pi (freq_out - fout)/fref), reads "
        "+0.08 dB and 75.4 fs.  A noise-free run with a 1e-4 rad tone on the "
        "VCO gives -3.04 / -2.99 / -2.30 dB at 100 / 400 / 1600 kHz for the "
        "record and 0.00 dB at all three for the rebuilt phase.  Stock, all "
        "five SSPLL presets: record 0.910-0.941 of the model's same-band "
        "jitter, rebuilt phase 1.004-1.010.  With the record advanced on the "
        "frequency the cycle ran at (two lines, tried in a scratch copy and "
        "not applied) the oscillator-only run reads 74.4 fs and the five "
        "stock presets 0.993-1.009 of the model, worst band 0.35-0.41 dB "
        "where it is 0.73-1.14 dB now.",
        _PY + "import numpy as np; p=m('sspll_19p2m_4p8g'," + _VCO_ONLY + "); "
        "s=p.simulate(200000,seed=1); r=s.phase_err_out-2*np.pi*(s.freq_out-"
        "p.cfg.fout)/p.cfg.fref; print(p.analyze().jitter_fs, s.jitter_fs, "
        "np.std(s.phase_err_out[50000:])/np.std(r[50000:]))\"",
        "Every SSPLL time-domain jitter is 6-9 % low on the stock presets and "
        "25 % low for the oscillator's and the filter resistors' share of it; "
        "this is most of what the SSPLL's simulate/analyze ratio (0.89-0.93) "
        "has been.  The model is the one that is right here.  Fixing the "
        "record moves every SSPLL time-domain number.",
        ("src/pllsim/arch/sspll.py",),
        "test_sspll_record_is_a_period_ahead_of_its_own_noise"),
    Finding(
        "VHOLD", "wrong-quiet",
        "the default analog engines hold the end-of-cycle control voltage for the whole period",
        "At fine_oversample = 1 the CPPLL, SPLL and SSPLL kernels set the VCO "
        "frequency from the control voltage read once, at the end of the "
        "cycle, and hold it.  A VCO integrates the ripple the charge leaves "
        "on its way from C2 to C1; with a filter time constant near Tref a "
        "hold sees part of it.  Loop gain of the hold over that of a VCO "
        "integrating continuously (both exact, from the filter matrices, at "
        "f_ugb/10): 0.807 on cppll_19p2m_4p8g, 0.908 on spll_100m_8g, 0.67 on "
        "sspll_19p2m_4p8g, 0.82-0.88 on the fractional presets, 0.999 on "
        "bench_dadalt03 -- it follows the filter's time constants against "
        "Tref, not f_ugb/fref.  The continuous-time gain analyze() uses on "
        "the CPPLL and SPLL is within 2e-4 of the integrating one, so there "
        "the model is right and the run has less loop gain: oscillator only, "
        "f_ugb/10..f_ugb/2, run over model +1.93 dB (the hold predicts +1.87) "
        "and +0.91 dB (+0.88); a noise-free tone on the CPPLL's VCO follows "
        "the hold's 1/(1+G) to 0.1 dB at seven frequencies and misses the "
        "model's by 2.0 dB below the bandwidth.  The SSPLL's analyze() uses "
        "the same hold (charge_tf_z), so its two domains agree with each "
        "other and both carry 0.67 of the loop gain a real VCO would have.  "
        "The stock comparison does not see any of it: in band the reference "
        "and pump dominate, and their closed-loop gain is N whatever the "
        "loop gain is.",
        _PY + "p=m('cppll_19p2m_4p8g',{'cp.temp_k':'1e-9','cp.noise_a2hz':"
        "'1e-60','ref_pn_dbchz':'-300','div_pn_dbchz':'-300'}); "
        "print(p.analyze().jitter_fs, p.simulate(200000,seed=1).jitter_fs)\"",
        "Oscillator and filter-resistor noise inside the bandwidth read 10 % "
        "high in rms on the stock CPPLL run and 5 % on the SPLL's; the pinned "
        "CPPLL 'CT knee' gaps (cppll-ugb-x1.6, x1.9, pm45) were attributed to "
        "the continuous-time model and have not been re-examined against "
        "this.  fine_oversample > 1 integrates the ripple and would be the "
        "way out, but its record has a problem of its own (FINEDIV); with "
        "that one removed in a scratch copy the stock CPPLL reads 256.4 fs "
        "at 4x against the model's 257.2, and 243.3 at 1x.",
        ("src/pllsim/arch/cppll.py", "src/pllsim/arch/spll.py",
         "src/pllsim/arch/sspll.py"),
        "test_default_engines_hold_the_control_voltage"),
    Finding(
        "FINEDIV", "wrong-quiet",
        "with noise on, the fine record's jitter is several times the cycle-rate record's",
        "Oscillator only, 100k cycles, seed 2.  cppll_19p2m_4p8g: 81.6 fs at "
        "fine_oversample = 1 (analyze() 74.5), then 325.6 / 487.3 / 559.3 fs "
        "at 2 / 4 / 8.  sspll_19p2m_4p8g: 56.1 fs, then 554.6 / 856.6 / "
        "1013.3.  spll_100m_8g: 51.7, then 72.4 / 86.8 / 90.1.  It is not "
        "ripple -- the same runs with noise off read 0.24 fs and 0.00 fs -- "
        "and it is not the wider band: 479.6 of the CPPLL's 487.3 fs sits "
        "between 1 kHz and 100 kHz, where the loop should be suppressing the "
        "oscillator hardest.  Stock presets at 4x: 243 -> 572 fs, 139 -> 878 "
        "fs, 197 -> 227 fs, under a note that says the difference is "
        "intra-period ripple.  Cause: with fine_oversample > 1 the recorded "
        "phase integrates all M sub-samples of the frequency while the "
        "divider edge (CPPLL, SPLL) and the sampled phase (SSPLL) still "
        "advance on the last one alone, so the loop regulates a phase the "
        "record is not.  Advanced on the mean of the sub-samples instead "
        "(three lines a kernel, tried on the CPPLL and SSPLL in a scratch "
        "copy and not applied) the oscillator-only 4x reading is 73.2 fs on "
        "the CPPLL and its stock one 256.4 fs -- analyze() says 74.5 and "
        "257.2 -- and 41.2 / 149.6 fs on the SSPLL, which still has SSREC.  "
        "Found while checking that the filter resistors reach the fine "
        "record.",
        _PY + "p=m('cppll_19p2m_4p8g',{'cp.temp_k':'1e-9','cp.noise_a2hz':"
        "'1e-60','ref_pn_dbchz':'-300','div_pn_dbchz':'-300'}); "
        "print([p.simulate(100000,seed=2,fine_oversample=k).jitter_fs "
        "for k in (1,2,4,8)])\"",
        "jitter_fs from a fine_oversample run with noise on is not usable on "
        "the three analog loops, and the note attached to it gives the wrong "
        "reason.  The spur readings the option exists for are taken with the "
        "record's lines, not its integral, and are not shown to be affected.",
        ("src/pllsim/arch/cppll.py", "src/pllsim/arch/spll.py",
         "src/pllsim/arch/sspll.py"),
        "test_fine_record_jitter_is_not_the_cycle_rate_jitter"),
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
