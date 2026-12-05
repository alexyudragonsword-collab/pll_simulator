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
    "free-run": "ILCM/MDLL: the free-running error is analyze()'s own "
                "f_free_error argument; it is not derived from osc.f0",
    "band": "picks or places a coarse band; Kvco is the same in every band, "
            "so the linear model does not change",
    "subtractive": "subtractive dither adds no noise term by construction "
                   "(issue #80); analyze() only reflects it in the integer-N "
                   "dead-zone note",
    "estimate": "a designer's estimate of the gain error left after "
                "calibration, for analyze()'s spur and residue terms; "
                "simulate() runs the calibration itself (its own "
                "dtc_gain_init_error option) and does not read the estimate",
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
        D("filt.c1", "total", "run"),
        D("filt.r2", "total", "run"),
        D("filt.c2", "total", "run"),
        D("filt.r3", "total", "run"),
        D("filt.c3", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("div_pn_dbchz", "total", "run"),
        D("div_pn_fc", "total", "run"),
        D("frac.mash_order", "total", "run"),
        D("frac.bits", "spurs", "run"),
        D("frac.dtc.t_res", "total", "run"),
        # one bit less (11) still covers the residue: analyze() moves by 1e-10 dB,
        # which is arithmetic, not the field.  10 bits is the first width that
        # clips, and both domains read that (spurs +27..+51 dB).
        D("frac.dtc.n_bits", "spurs", "run", step="10"),
        D("frac.dtc.inl_poly", "spurs", "run"),
        D("frac.dtc.inl_sin", "spurs", "run"),
        D("frac.dtc.jitter_rms_s", "total", "run"),
        D("frac.dtc.gain_error_residual", "total", None, why="estimate"),
        D("frac.dtc_cal.mu", None, "cal", why="acq"),
        D("frac.dtc_cal.gear_shift_n", None, "cal", why="acq"),
        D("frac.dtc_cal.mu_final", None, "cal",
          when={"frac.dtc_cal.gear_shift_n": "500"},
          why="acq"),
        D("ref_doubler_duty_err", None, "run", finding="DBL"),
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
        D("osc.nl1", None, "run", finding="NL"),
        D("osc.nl2", None, "run", finding="NL"),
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
        D("frac.dtc.gain_error_residual", "total", None, why="estimate"),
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
        D("osc.nl1", None, "run", finding="NL"),
        D("osc.nl2", None, "run", finding="NL"),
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
        D("frac.dtc.gain_error_residual", "total", None, why="estimate"),
        D("frac.dtc_cal.mu", None, "run", why="acq"),
        D("frac.dtc_cal.gear_shift_n", None, "run", why="acq"),
        D("frac.dtc_cal.mu_final", None, "run",
          when={"frac.dtc_cal.gear_shift_n": "500"},
          why="acq"),
        D("int_band", "band", "post"),
    ]),
    # 37 fields
    "ADPLL:tdc": ("adpll_100m_10g", [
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
        D("osc.band_step_hz", None, None, finding="INERT"),
        D("osc.n_bands", refused="OscConfig band_step_hz must be positive"),
        D("osc.v_min", None, "run", finding="RAIL"),
        D("osc.v_max", None, "run", finding="RAIL"),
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
        D("tdc.gain_error", None, "run", finding="TDCGE"),
        D("tdc.dither_lsb", None, "run", why="subtractive"),
        D("tdc.dither_gain_error", "total", "run", when={"tdc.dither_lsb": "20"}, unmet="refused"),
        D("dco_dither_order", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("kdco_est_error", "total", "run"),
        D("bb_jitter_rms_s", None, None, finding="INERT"),
        D("bb_meta_window_s", None, None, finding="INERT"),
        D("div_pn_dbchz", refused="tdc mode has no feedback divider (the TDC"),
        D("div_pn_fc", refused="tdc mode has no feedback divider (the TDC"),
        D("int_band", "band", "post"),
    ]),
    # 41 fields
    "ADPLL:dtc_bbpd": ("adpll_bb_100m_10g", [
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
        D("osc.band_step_hz", None, None, finding="INERT"),
        D("osc.n_bands", refused="OscConfig band_step_hz must be positive"),
        D("osc.v_min", None, "run", finding="RAIL"),
        D("osc.v_max", None, "run", finding="RAIL"),
        D("osc.pull_lock_range_hz", "spurs", "run", when={"osc.pull_offset_hz": "5e6"}),
        D("osc.pull_offset_hz", "spurs", "run", when={"osc.pull_lock_range_hz": "2e6"}),
        D("dlf.alpha", "total", "run"),
        D("dlf.rho", "total", "run"),
        D("dlf.iir_lambdas", "total", None, finding="IIR"),
        D("mode", skip="structural"),
        D("dco_dither_order", "total", "run"),
        D("ref_pn_dbchz", "total", "run"),
        D("ref_pn_fc", "total", "run"),
        D("kdco_est_error", refused="kdco_est_error applies to the counter/TDC"),
        D("frac.mash_order", "total", "run"),
        D("frac.bits", "spurs", "run"),
        D("frac.dtc.t_res", "total", "run"),
        # as on the CPPLL, but this DTC first clips at 8 bits (spurs +47..+72 dB)
        D("frac.dtc.n_bits", "spurs", "run", step="8"),
        D("frac.dtc.inl_poly", "spurs", "run"),
        D("frac.dtc.inl_sin", "spurs", "run"),
        D("frac.dtc.jitter_rms_s", "total", "run"),
        D("frac.dtc.gain_error_residual", "total", None, why="estimate"),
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
        D("osc.f0", None, "run", why="free-run"),
        D("osc.gain", None, None, finding="INERT"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.nl2", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.pushing_hz_v", refused="ILCM does not evaluate a tuning law, so"),
        D("osc.band_step_hz", None, None, finding="INERT"),
        D("osc.n_bands", refused="OscConfig band_step_hz must be positive"),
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
        D("ftl", None, "run", why="acq"),
        D("ftl_f_lsb", None, "run", why="acq"),
        D("ftl_mu", None, "run", why="acq"),
        D("ftl_det_offset_s", None, "run", why="static"),
        D("timing_cal", None, "run", why="acq"),
        D("timing_cal_step_s", None, "run",
          when={"timing_cal": "true", "ftl_det_offset_s": "2e-12"},
          why="acq"),
        D("int_band", "band", "post"),
    ]),
    # 22 fields
    "MDLL": ("mdll_150m_2p4g", [
        D("fref", "total", "run"),
        D("fout", "total", "run"),
        D("osc.f0", None, "run", why="free-run"),
        D("osc.gain", None, "run", why="acq"),
        D("osc.pn_dbchz", "total", "run"),
        D("osc.pn_foffset", "total", "run"),
        D("osc.pn_f1f3", "total", "run"),
        D("osc.pn_floor_dbchz", "total", "run"),
        D("osc.nl1", None, "run", finding="MDLLNL"),
        D("osc.nl2", None, "run", finding="MDLLNL"),
        D("osc.pushing_hz_v", None, "run",
          ctx={"supply_ripple": [0.05, 1000000.0]},
          why="stimulus"),
        D("osc.band_step_hz", None, None, finding="INERT"),
        D("osc.n_bands", refused="OscConfig band_step_hz must be positive"),
        D("osc.v_min", None, "run", finding="RAIL"),
        D("osc.v_max", None, "run", finding="RAIL"),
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
# ctx) | ("refused", text) | ("same", why-or-finding).  The reader is the
# run record; unmet conditions must leave it bit-identical.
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
        "mod_freq": ("moves",), "mod_dp_gain": ("moves", {}, _MOD),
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
        "mod_freq": ("moves",), "mod_dp_gain": ("moves", {}, _MOD),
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
        "supply_ripple": ("same", "OPTS"),
    },
    "MDLL": {
        "noise": ("moves",), "calibration": ("moves",), "seed": ("moves",),
        "f_free_error": ("moves",), "fine_oversample": ("moves",),
        "supply_ripple": ("moves", _PUSH, {}),
    },
}
# The same DTC options on the integer-N presets, which have no DTC: accepted
# and ignored, where the TDC-mode ADPLL refuses them.  Finding OPTS.
OPTIONS_IGNORED_ON_INTEGER_N = {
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
    "kvco": (_ALL - {"ILCM", "MDLL"}, {"ILCM": "INERT", "MDLL": "acq"}),
    "f0": (_ANALOG, {"ADPLL:tdc": "recentred", "ADPLL:dtc_bbpd": "recentred",
                     "ILCM": "CORNERF0", "MDLL": "CORNERF0"}),
    "icp": ({"CPPLL"}, dict.fromkeys(_ALL - {"CPPLL"}, "n/a")),
    "res": (_ANALOG, dict.fromkeys(_ALL - _ANALOG, "n/a")),
    "cap": (_ANALOG, dict.fromkeys(_ALL - _ANALOG, "n/a")),
    "gm": ({"SSPLL", "SPLL"}, dict.fromkeys(_ALL - {"SSPLL", "SPLL"}, "n/a")),
    "tdelay": (_ALL - {"ILCM", "MDLL"}, {"ILCM": "n/a", "MDLL": "n/a"}),
    "pn_db": (_ALL, {}),
    "ref_pn_db": (_ALL, {}),
    "temp_c": ({"SSPLL", "SPLL"}, {"CPPLL": "TEMP", "ADPLL:tdc": "n/a",
                                   "ADPLL:dtc_bbpd": "n/a", "ILCM": "n/a", "MDLL": "n/a"}),
    "vdd": (set(), dict.fromkeys(_ALL, "VDD")),
    "vdd_nominal_v": (set(), dict.fromkeys(_ALL, "VDD")),
}

# Dataclass fields a preset's config tree has but no form, JSON file or
# reference page can reach.  Pinned so a new one shows up as a failure.
NOT_IN_FORMS = {
    "frac.frac": "derived from fout/fref after every edit (guiutil._DERIVED_PATHS)",
    "frac": "None on integer-N presets: a form cannot build a sub-config",
    "tdc": "None in dtc_bbpd mode: a form cannot build a sub-config",
    "lock_detect": "INV",
    "frac.dtc_lut_cal": "INV",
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
FINDINGS: list[Finding] = [
    Finding(
        "IIR", "single-domain",
        "dlf.iir_lambdas acts in analyze() only when mode='dtc_bbpd'",
        "adpll_bb_100m_10g, dlf.iir_lambdas () -> (0.1,): analyze() phase margin "
        "82.8 -> 42.1 deg, jitter 153.88 -> 144.73 fs ((0.02,): 14.6 deg, 251.97 fs); "
        "simulate(200000, seed=1) is bit-identical, 140.69 fs for all three.  "
        "adpll_bbpd_kernel takes dlf_alpha and dlf_rho and no IIR state; the TDC "
        "kernel has the IIR (same edit there: simulate 103.38 -> 242.08 fs).",
        _PY + "p=m('adpll_bb_100m_10g',{'dlf.iir_lambdas':'(0.02,)'}); "
        "print(p.analyze().loop.pm_deg, p.simulate(200000,seed=1).jitter_fs)\"",
        "A bang-bang loop designed with an IIR pole reads 14.6 deg of margin in the "
        "linear model and the stock loop in the time domain; the two domains describe "
        "different circuits and nothing says so.",
        ("src/pllsim/arch/adpll.py",), "SPEC row ADPLL:dtc_bbpd dlf.iir_lambdas"),
    Finding(
        "TDCGE", "single-domain",
        "tdc.gain_error acts in simulate() only; analyze() still says 'ideal TDC'",
        "adpll_100m_10g, tdc.gain_error 0 -> 0.05 (the value examples/ex05 uses): "
        "analyze() is identical, 118.09 fs, no spur, and keeps the note 'fractional "
        "FCW with an ideal TDC'; simulate(400000, seed=1) goes 105.9 -> 601.7 fs "
        "with the 600 kHz fractional spur at -74.7 -> -32.3 dBc.  At 0.3: 3070.9 fs.",
        _PY + "p=m('adpll_100m_10g',{'tdc.gain_error':'0.05'}); "
        "print(p.analyze().jitter_fs, p.simulate(400000,seed=1).jitter_fs)\"",
        "The fractional spur a TDC gain error makes is the first-order effect of the "
        "field, and the linear model has neither the spur nor a note.  A 5.7x jitter "
        "disagreement between the domains on a one-field edit.",
        ("src/pllsim/arch/adpll.py", "src/pllsim/core/tdcspurs.py"),
        "SPEC row ADPLL:tdc tdc.gain_error"),
    Finding(
        "NL", "single-domain",
        "osc.nl1 / nl2 act in simulate() only on the SSPLL and SPLL",
        "spll_100m_8g, osc.nl1 0 -> 0.5 (Kvco at the operating point x1.73): "
        "analyze() unchanged, 207.61 fs, PM 68.7 deg; simulate(200000, seed=1) "
        "196.17 -> 34203 fs with 'loop never reached the configured fout'.  One "
        "notch (0.1): simulate 196.17 -> 210.79 fs, analyze unchanged.  "
        "sspll_19p2m_4p8g: 134.60 -> 140.34 (0.1) -> 160.57 fs (0.5), analyze "
        "152.39 fs throughout.  The CPPLL linearises at the operating point "
        "(OscConfig.kvco_at; same edit: UGB 948 -> 1351 kHz); sspll.py and spll.py "
        "use the nominal gain.",
        _PY + "p=m('spll_100m_8g',{'osc.nl1':'0.5'}); "
        "print(p.analyze().jitter_fs, p.simulate(200000,seed=1).jitter_fs)\"",
        "A tuning-law nonlinearity changes the loop gain; the linear model of two "
        "architectures does not see it, and reports a stable 69-degree loop for one "
        "that does not lock in the time domain.",
        ("src/pllsim/arch/sspll.py", "src/pllsim/arch/spll.py"),
        "SPEC rows SSPLL/SPLL osc.nl1, osc.nl2"),
    Finding(
        "MDLLNL", "wrong-quiet",
        "the MDLL accepts osc.nl1 / nl2 on a tuning word in LSB",
        "mdll_150m_2p4g, osc.nl1 0 -> 0.5: simulate(200000, seed=1) jitter "
        "281.17 fs -> 21 428 309 fs (21 ns) with 'loop never reached the configured "
        "fout'; analyze() unchanged at 345.41 fs.  One notch (0.1): 281.17 -> "
        "281.21 fs.  The ADPLL refuses the same fields for this reason ('per-volt "
        "coefficients and the DCO word is in LSB ... the engine would compute "
        "garbage'); the ILCM refuses them too.",
        _PY + "p=m('mdll_150m_2p4g',{'osc.nl1':'0.5'}); "
        "print(p.analyze().jitter_fs, p.simulate(200000,seed=1).jitter_fs)\"",
        "A per-volt coefficient applied to an integer word is not a DCO model.  Two "
        "of the three word-tuned engines refuse it; the third computes with it.",
        ("src/pllsim/arch/mdll.py",), "SPEC rows MDLL osc.nl1, osc.nl2"),
    Finding(
        "DBL", "single-domain",
        "ref_doubler_duty_err acts in simulate() only",
        "cppll_19p2m_4p8g, ref_doubler_duty_err 0 -> 0.02: simulate(200000, seed=1) "
        "reports a spur at fref/2 = 9.6 MHz of -2.0 dBc and 235.35 -> 268.44 fs; "
        "analyze() is identical (258.30 fs, spurs: ref_spur -102.3 dBc only).",
        _PY + "p=m('cppll_19p2m_4p8g',{'ref_doubler_duty_err':'0.02'}); "
        "print(p.analyze().spurs_analytic, p.simulate(200000,seed=1).spurs_fft)\"",
        "The fref/2 spur is the whole point of the field and the spur table of the "
        "linear model does not contain it.",
        ("src/pllsim/arch/cppll.py",), "SPEC row CPPLL ref_doubler_duty_err"),
    Finding(
        "INERT", "never-read",
        "fields accepted by an engine that can never use them",
        "One notch leaves analyze() and simulate() bit-identical for: ILCM osc.gain "
        "(ilcm.py never references it, while its config refuses nl1, nl2, "
        "pushing_hz_v, v_min and v_max as 'would have no effect'); ADPLL mode='tdc' "
        "bb_jitter_rms_s and bb_meta_window_s (BBPD-only; the same mode refuses "
        "div_pn_* for exactly this reason); osc.band_step_hz on the ADPLL, ILCM and "
        "MDLL (all three refuse n_bands > 1, so no band step can ever act).",
        _PY + "a=m('ilcm_250m_12g'); b=m('ilcm_250m_12g',{'osc.gain':'5'}); "
        "print(a.simulate(4000,seed=1).jitter_fs == b.simulate(4000,seed=1).jitter_fs)\"",
        "Low on its own, but it is the 'reads correctly and does nothing' class: "
        "an ILCM corner sweep of Kvco is silently a no-op (see CORNER_AXES), and the "
        "three forms show a BBPD jitter box on a TDC loop.",
        ("src/pllsim/arch/ilcm.py", "src/pllsim/arch/adpll.py", "src/pllsim/arch/mdll.py"),
        "SPEC rows with finding INERT"),
    Finding(
        "RAIL", "single-domain",
        "a tuning range that cannot reach fout is noted by analyze() for the "
        "analog loops only",
        "adpll_100m_10g needs word 2515; osc.v_max = 2489.85: analyze() identical "
        "(118.1 fs, no note), simulate(40000, seed=1) 'loop never reached the "
        "configured fout', 1056 fs.  cppll_19p2m_4p8g with v_max just under its "
        "0.833 V: analyze() adds 'fout needs v_ctrl=+0.83 V but the law is limited "
        "at v_max'.  Same silence on the MDLL (osc.v_min / v_max one notch: "
        "simulate moves, analyze does not).",
        _PY + "p=m('adpll_100m_10g',{'osc.v_max':'2489.85'}); "
        "print(p.analyze().notes, p.simulate(40000,seed=1).notes)\"",
        "analyze() evaluates the ADPLL and MDLL at an operating point the loop cannot "
        "occupy and does not say so; core.boundaries.tuning_law_railed exists and "
        "the analog engines use it.",
        ("src/pllsim/arch/adpll.py", "src/pllsim/arch/mdll.py"),
        "SPEC rows ADPLL/MDLL osc.v_min, osc.v_max"),
    Finding(
        "FREERR", "wrong-quiet",
        "ILCM/MDLL analyze(f_free_error) far outside the lock range returns a "
        "spur above the carrier and no warning",
        "ilcm_250m_12g states 'lock range |f_free-N*fref| < 75.0 MHz'.  "
        "analyze(f_free_error=3.6e8): inj_spur_ref_offset = +3.2 dBc, jitter "
        "113.33 fs as at zero error, same three notes.  simulate(40000, seed=1, "
        "f_free_error=3.6e8): 2684 fs, 'still settling'.  mdll_150m_2p4g: ref_spur "
        "+7.6 dBc at 3.6e8, 345.41 fs unchanged; simulate 'loop never reached the "
        "configured fout'.  Also: the ILCM's analytic spur ignores ftl (-16.8 dBc "
        "at 36 MHz with the FTL on or off; simulate with the FTL on nulls it).",
        _PY + "print(m('ilcm_250m_12g').analyze(f_free_error=3.6e8).spurs_analytic)\"",
        "A small-angle spur formula evaluated five times past the lock range the "
        "same call prints.  A positive dBc is the kind of number that should not "
        "leave the function without a note.",
        ("src/pllsim/arch/ilcm.py", "src/pllsim/arch/mdll.py"),
        "test_free_error_past_the_lock_range_is_not_flagged"),
    Finding(
        "DIV0", "crash",
        "postprocess divides by zero on a noise-free run that settles exactly",
        "sspll_19p2m_4p8g with fref = 9.6 MHz, simulate(4000, seed=1, noise=False): "
        "ZeroDivisionError at core/engine.py, in the 'still settling' note -- the "
        "condition guards the late-half spread with max(late, 1e-30), the message "
        "formats early / late.  No stock preset reaches it; a deterministic run "
        "whose second half is perfectly static and whose first is not does.",
        _PY + "m('sspll_19p2m_4p8g',{'fref':'9.6M'}).simulate(4000,seed=1,noise=False)\"",
        "noise=False is how fmcw_radar runs its chirp trajectory with an external "
        "noise file.  The crash replaces the one note that would have said the run "
        "was still settling.",
        ("src/pllsim/core/engine.py",),
        "test_noise_free_exact_settle_crashes_postprocess"),
    Finding(
        "OPTS", "ignored",
        "simulate() options accepted and ignored by engines that cannot use them",
        "dtc_gain_init_error=0.05 and dtc_gain_drift on cppll_19p2m_4p8g, "
        "sspll_19p2m_4p8g and spll_100m_8g (integer-N, no DTC): run bit-identical; "
        "the TDC-mode ADPLL raises ValueError for the same two options.  "
        "supply_ripple on the ILCM: bit-identical always, because its config refuses "
        "the pushing_hz_v it would act through.  mod_dp_gain without mod_freq: "
        "bit-identical on the SSPLL and TDC-mode ADPLL (dtc_bbpd refuses it).",
        _PY + "a=m('cppll_19p2m_4p8g').simulate(4000,seed=1); "
        "b=m('cppll_19p2m_4p8g').simulate(4000,seed=1,dtc_gain_init_error=0.05); "
        "print((a.phase_err_out==b.phase_err_out).all())\"",
        "The GUIs are shielded (guiutil.simulate_kwargs filters by architecture); a "
        "script is not.  A drift-tracking experiment on an integer-N preset runs "
        "and returns a clean record with no drift in it.",
        ("src/pllsim/arch/cppll.py", "src/pllsim/arch/sspll.py",
         "src/pllsim/arch/spll.py", "src/pllsim/arch/ilcm.py"),
        "test_run_option, test_dtc_options_are_ignored_on_integer_n"),
    Finding(
        "GATE", "test-hole",
        "tests/test_field_sensitivity.py checks nothing on the ILCM and MDLL",
        "Its analyze() signature holds round(pm_deg, 6); both architectures report "
        "pm_deg = NaN, and nan != nan, so the signature of an unchanged config "
        "differs from itself and every field counts as moved.  Measured: the "
        "signature of two fresh instances is unequal for ilcm_250m_12g, "
        "mdll_150m_2p4g, bench_helal09_ilcm_50m_3p2g and bench_elshazly13_mdll_"
        "375m_1p5g, equal for the other 14 presets.  ILCM osc.gain (finding INERT) "
        "sat behind it.",
        "python -c \"import tests.test_field_sensitivity as g; "
        "from pllsim.guiutil import make_pll as m; "
        "print(g._sig_analyze(m('ilcm_250m_12g').analyze()) == "
        "g._sig_analyze(m('ilcm_250m_12g').analyze()))\"",
        "Four of 18 presets, two of six architectures, have passed the per-field "
        "gate on every push without being examined.",
        ("tests/test_field_sensitivity.py",),
        "test_the_older_gate_cannot_fail_on_ilcm_and_mdll"),
    Finding(
        "VDD", "never-read",
        "the corner vdd axis still moves no reported number",
        "Corner.vdd acts by shifting osc.f0 through pushing_hz_v.  All 18 presets "
        "have pushing_hz_v = 0, so SS_125C_0.9V and FF_-40C_1.1V carry a supply "
        "that does nothing.  With pushing set (cppll_19p2m_4p8g, 10 MHz/V, vdd 0.9) "
        "the report row is still identical -- jitter 258.304313 fs, the number the "
        "original vdd defect was found by -- because a shifted f0 changes no "
        "analyze() output under a linear tuning law.  It moves only with osc.nl1 "
        "set as well (283.95 -> 284.39 fs) or when the shift trips the "
        "tuning-swing note (pushing 2 GHz/V).",
        "python -c \"from pllsim.corners import Corner, corner_report as r; "
        "from pllsim.guiutil import make_pll as m; o={'osc.pushing_hz_v':'1e7'}; "
        "print(r(m('cppll_19p2m_4p8g',o),[Corner('a'),Corner('b',vdd=0.9)]))\"",
        "The corner names promise a supply corner.  The axis was repaired once "
        "(it used to touch no equation) and is still unreadable in every stock "
        "report.",
        ("src/pllsim/corners.py",), "test_corner_axis"),
    Finding(
        "TEMP", "never-read",
        "the corner temperature does not reach the CPPLL's resistor noise",
        "cppll_19p2m_4p8g, Corner(temp_c=125): row identical, 258.304313 fs.  The "
        "loop-filter resistors are built as ResistorNoise(r_ohm=...) with the "
        "default 300 K; they contribute 47.7 fs (r2) and 17.8 fs (r3) of 258.3 fs "
        "and should rise 1.23 dB from 27 to 125 C.  The sampling loops have a "
        "temp_k field and do move (sspll_19p2m_4p8g 152.390 -> 152.585 fs).",
        "python -c \"from pllsim.corners import Corner, corner_report as r; "
        "from pllsim.guiutil import make_pll as m; "
        "print(r(m('cppll_19p2m_4p8g'),[Corner('a'),Corner('b',temp_c=125.0)]))\"",
        "SS_125C and SF_125C run the CPPLL's thermal noise at room temperature.",
        ("src/pllsim/corners.py", "src/pllsim/arch/cppll.py"), "test_corner_axis"),
    Finding(
        "CORNERF0", "never-read",
        "the corner f0 axis is invisible for the ILCM and MDLL",
        "Corner(f0=0.97) on ilcm_250m_12g and mdll_150m_2p4g: report row identical.  "
        "Their simulate() reads osc.f0 as the free-running error (one notch on "
        "osc.f0 moves the run), but corner_report calls analyze() with its default "
        "f_free_error = 0.  3 % of 12 GHz is 360 MHz against a 75 MHz lock range.",
        "python -c \"from pllsim.corners import Corner, corner_report as r; "
        "from pllsim.guiutil import make_pll as m; "
        "print(r(m('ilcm_250m_12g'),[Corner('a'),Corner('b',f0=0.97)]))\"",
        "For an injection-locked multiplier the free-running error is the "
        "first-order corner sensitivity, and the corner table shows it immune.",
        ("src/pllsim/corners.py", "src/pllsim/arch/ilcm.py", "src/pllsim/arch/mdll.py"),
        "test_corner_axis"),
    Finding(
        "INV", "inventory",
        "where the inventory and the code disagree",
        "(1) CPPLLConfig.lock_detect (blocks.lockdetect.LockDetectConfig: window_s, "
        "count, down_weight) and FracConfig.dtc_lut_cal are None in all 18 presets, "
        "so no form, config file or reference page can set them -- while "
        "docs/gen_config_reference.py carries a 'lock_detect' group heading that "
        "never renders.  The detector itself works (all three fields are readable "
        "at window_s = 10 ps).  (2) adpll_100m_10g and adpll_bb_100m_10g are "
        "10.0503 GHz presets (FCW 100.503); the other 16 names match their configs "
        "within 0.2 %.  Issue #76 traced a blind spot to exactly this: every "
        "TDC-ADPLL test point derived from a preset that is fractional under an "
        "integer-looking name.  (3) A config file's 'arch' and 'pllsim' keys are "
        "written and never checked: a cppll_19p2m_4p8g file edited to arch 'ADPLL' "
        "loads as the CPPLL.  (4) Any form edit re-derives frac.frac as "
        "(fout/fref) % 1, which is not the preset's literal: on cppll_frac_38p4m_6g "
        "an edit to an unrelated field (or an empty edit) moves frac_offset_hz "
        "9696000.0 -> 9695999.999999912 and the analytic spurs in the 9th digit, "
        "so a fractional preset and the same preset after a no-op form round trip "
        "are not bit-identical.",
        "python -c \"from pllsim import presets as p; "
        "print(p.adpll_100m_10g().cfg.fout, "
        "[n for n,f in p.ALL_PRESETS.items() if f().cfg.__dict__.get('lock_detect')])\"",
        "None changes a number.  Recorded because the reference page is the "
        "inventory this audit trusts, and these are the places it is not the code.",
        ("docs/gen_config_reference.py", "src/pllsim/presets.py", "src/pllsim/guiutil.py"),
        "test_fields_no_form_can_reach, test_preset_names_match_their_configs, "
        "test_config_file_keys, test_an_empty_form_edit_moves_a_fractional_preset"),
]
FINDING_IDS = {f.id for f in FINDINGS}


def rows():
    for arch, (preset, ds) in SPEC.items():
        for d in ds:
            yield arch, preset, d


def summary() -> dict[str, int]:
    out = {"fields": 0, "passes": 0, "conditional": 0, "single-domain": 0,
           "refused": 0, "finding": 0, "skipped": 0}
    for _a, _p, d in rows():
        out["fields"] += 1
        out[d.kind] += 1
    return out
