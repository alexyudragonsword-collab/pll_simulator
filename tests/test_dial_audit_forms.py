"""Dial audit, fix PR F: what a form shows and what the reference page lists.

INERT   Eleven boxes in three forms did nothing or could only be refused:
        the ILCM's osc.gain (no tuning law is evaluated), the TDC loop's
        bb_jitter_rms_s and bb_meta_window_s (the bang-bang detector's), and
        the band bank on the ADPLL, ILCM and MDLL (no coarse-band search:
        osc.band_step_hz read by nothing, osc.n_bands accepted at 1 only).
        Each architecture's config now declares them (``unused_fields``);
        the forms, the config file and the reference page leave them out, a
        file written before still loads, and a hand-typed edit is refused
        with the reason.
INV     lock_detect and frac.dtc_lut_cal were documented nowhere, and the
        reference generator carried a heading for one that never rendered.
        The page now ends each architecture with what no form reaches.

The declarations themselves are dialled in tests/test_field_dial.py
(``test_unused_fields_are_read_by_nothing``); this file holds what follows
from them.  Old config files below were written by the code on main at
18e5daa, not constructed here.
"""
from __future__ import annotations

import hashlib
import json

import pytest

from pllsim import appbridge, presets
from pllsim.corners import SS_HOT, TT, Corner, apply_corner, corner_notes, corner_report
from pllsim.guiutil import (
    apply_overrides,
    config_from_dict,
    config_from_json,
    config_to_dict,
    enumerate_fields,
    make_pll,
    off_form_fields,
    unused_fields,
)

#: written by `config_to_json(make_pll(name), name)` on main (18e5daa)
OLD_ILCM = json.loads(
    '{"format": "pllsim-config/1", "pllsim": "0.9.6", "preset": "ilcm_250m_12g", '
    '"arch": "ILCM", "fields": {"fref": 250000000.0, "fout": 12000000000.0, '
    '"osc.f0": 12000000000.0, "osc.gain": 1.0, "osc.pn_dbchz": -105.0, '
    '"osc.pn_foffset": 1000000.0, "osc.pn_f1f3": 500000.0, '
    '"osc.pn_floor_dbchz": -145.0, "osc.nl1": 0.0, "osc.nl2": 0.0, '
    '"osc.pushing_hz_v": 0.0, "osc.band_step_hz": 0.0, "osc.n_bands": 1, '
    '"osc.v_min": null, "osc.v_max": null, "osc.pull_lock_range_hz": 0.0, '
    '"osc.pull_offset_hz": 0.0, "beta": 0.6, "q_tank": 8, "i_ratio": 0.15, '
    '"inj_jitter_rms_s": 1.5e-14, "ref_pn_dbchz": -155.0, "ref_pn_fc": 20000.0, '
    '"ftl": true, "ftl_f_lsb": 20000.0, "ftl_mu": 1.0, "ftl_det_offset_s": 0.0, '
    '"timing_cal": false, "timing_cal_step_s": 5e-14, '
    '"int_band": [1000.0, 100000000.0]}}')
OLD_ADPLL_TDC = json.loads(
    '{"format": "pllsim-config/1", "pllsim": "0.9.6", "preset": "adpll_100m_10g", '
    '"arch": "ADPLL", "fields": {"fref": 100000000.0, "fout": 10050300000.0, '
    '"osc.f0": 10000000000.0, "osc.gain": 20000.0, "osc.pn_dbchz": -112.0, '
    '"osc.pn_foffset": 1000000.0, "osc.pn_f1f3": 400000.0, '
    '"osc.pn_floor_dbchz": -150.0, "osc.nl1": 0.0, "osc.nl2": 0.0, '
    '"osc.pushing_hz_v": 0.0, "osc.band_step_hz": 0.0, "osc.n_bands": 1, '
    '"osc.v_min": null, "osc.v_max": null, "osc.pull_lock_range_hz": 0.0, '
    '"osc.pull_offset_hz": 0.0, "dlf.alpha": 0.0625, "dlf.rho": 0.00048828125, '
    '"dlf.iir_lambdas": [0.5], "mode": "tdc", "tdc.t_res": 5e-13, "tdc.n_bits": 8, '
    '"tdc.inl_sin": [], "tdc.jitter_rms_s": 0.0, "tdc.gain_error": 0.0, '
    '"tdc.dither_lsb": 0.0, "tdc.dither_gain_error": 0.0, "dco_dither_order": 1, '
    '"ref_pn_dbchz": -158.0, "ref_pn_fc": 20000.0, "kdco_est_error": 0.0, '
    '"bb_jitter_rms_s": 1e-13, "bb_meta_window_s": 0.0, "div_pn_dbchz": null, '
    '"div_pn_fc": null, "int_band": [1000.0, 100000000.0]}}')

#: what each reference preset's form no longer shows
HIDDEN = {
    "cppll_19p2m_4p8g": set(),
    "sspll_19p2m_4p8g": set(),
    "spll_100m_8g": set(),
    "adpll_100m_10p05g": {"osc.n_bands", "osc.band_step_hz", "bb_jitter_rms_s",
                       "bb_meta_window_s"},
    "adpll_bb_100m_10p05g": {"osc.n_bands", "osc.band_step_hz"},
    "ilcm_250m_12g": {"osc.gain", "osc.n_bands", "osc.band_step_hz"},
    "mdll_150m_2p4g": {"osc.n_bands", "osc.band_step_hz"},
}


def _bridge(method, **args):
    out = json.loads(appbridge.call(method, json.dumps(args)))
    return out["result"] if out["ok"] else out["error"]


# ------------------------------------------------------------ the forms
@pytest.mark.parametrize("name", sorted(HIDDEN))
def test_the_form_leaves_out_what_the_engine_never_reads(name):
    cfg = presets.ALL_PRESETS[name]().cfg
    shown = {s.path for s in enumerate_fields(cfg)}
    every = {s.path for s in enumerate_fields(cfg, unused=True)}
    assert every - shown == HIDDEN[name] == set(unused_fields(cfg))
    # the config file and the phone's form are that same list
    assert set(config_to_dict(make_pll(name), name)["fields"]) == shown
    assert {f["path"] for f in _bridge("fields", preset=name)["fields"]} == shown


def test_every_preset_declares_only_fields_it_has():
    """A declaration naming a path the config does not have would hide
    nothing and say it had."""
    seen = 0
    for name, make in presets.ALL_PRESETS.items():
        cfg = make().cfg
        every = {s.path for s in enumerate_fields(cfg, unused=True)}
        unused = unused_fields(cfg)
        assert set(unused) <= every, name
        assert all(len(why) > 30 for why in unused.values()), name
        seen += bool(unused)
    assert seen == 7          # 3 ADPLL (tdc + 2 bbpd), 2 ILCM, 2 MDLL presets


def test_the_bang_bang_fields_follow_the_mode():
    """Hidden on the TDC loop, shown -- and read -- on the bang-bang one."""
    tdc = {s.path for s in enumerate_fields(make_pll("adpll_100m_10p05g").cfg)}
    bb = {s.path for s in enumerate_fields(make_pll("adpll_bb_100m_10p05g").cfg)}
    assert not {"bb_jitter_rms_s", "bb_meta_window_s"} & tdc
    assert {"bb_jitter_rms_s", "bb_meta_window_s"} <= bb
    a = make_pll("adpll_bb_100m_10p05g").analyze().jitter_fs
    b = make_pll("adpll_bb_100m_10p05g", {"bb_jitter_rms_s": "300f"}).analyze().jitter_fs
    # 141.83 / 143.65 until issue #94 took the copy of the plateau at fref
    # out of the figure; the field moves it more now, not less (4.0 % from
    # 1.3 %), because what it moves is no longer diluted by that copy
    assert (round(a, 2), round(b, 2)) == (107.72, 112.03)


def test_a_field_the_engine_reads_is_not_hidden_elsewhere():
    """osc.gain is the MDLL's tuning DAC and every PLL's Kvco: hidden on the
    ILCM only."""
    for name, make in presets.ALL_PRESETS.items():
        shown = {s.path for s in enumerate_fields(make().cfg)}
        ilcm = type(make().cfg).__name__ == "ILCMConfig"
        assert ("osc.gain" in shown) != ilcm, name


# ---------------------------------------------------------- old files
@pytest.mark.parametrize("old", [OLD_ILCM, OLD_ADPLL_TDC],
                         ids=["ilcm", "adpll_tdc"])
def test_a_config_file_written_before_still_loads(old):
    # the ADPLL file names its preset as it was called then (adpll_100m_10g);
    # what loading returns is the name it has now
    name = presets.canonical_name(old["preset"])
    assert (name == old["preset"]) == (old is OLD_ILCM)
    pll, got = config_from_dict(old)
    assert got == name
    stock = make_pll(name)
    assert pll.analyze().jitter_fs == stock.analyze().jitter_fs
    again = config_to_dict(pll, name)
    assert set(old["fields"]) - set(again["fields"]) == HIDDEN[name]
    # fields that did not exist when the file was written take their default,
    # which is the behaviour the file was written under (issue #97: the
    # reference rises 10 dB/dec below its corner unless told otherwise)
    # (issue #107: no phase-noise table, so the triple the file holds is
    # still the oscillator -- and the ADPLL, which refuses a table, loads a
    # file that says "none")
    added = set(again["fields"]) - set(old["fields"])
    assert added == {"ref_pn_slope", "osc.pn_table"}
    assert again["fields"]["ref_pn_slope"] == 10.0
    assert again["fields"]["osc.pn_table"] is None
    assert all(again["fields"][k] == old["fields"][k]
               for k in again["fields"] if k not in added)
    # through the CLI's loader and the phone's
    assert config_from_json(json.dumps(old))[1] == name
    assert _bridge("config_import", text=json.dumps(old))["preset"] == name


def test_an_old_file_keeps_the_value_it_carries():
    """Loaded into the config as it always was, not dropped: the object is
    what the file says, and nothing reads it."""
    old = json.loads(json.dumps(OLD_ILCM))
    old["fields"]["osc.gain"] = 5.0e6
    pll, _ = config_from_dict(old)
    assert pll.cfg.osc.gain == 5.0e6
    assert pll.analyze().jitter_fs == make_pll("ilcm_250m_12g").analyze().jitter_fs
    a = pll.simulate(4000, seed=1).jitter_fs
    assert a == make_pll("ilcm_250m_12g").simulate(4000, seed=1).jitter_fs


def test_an_old_file_asking_for_a_band_bank_is_still_refused():
    """Compatibility is for what used to load.  Two bands never did."""
    old = json.loads(json.dumps(OLD_ILCM))
    old["fields"].update({"osc.n_bands": 2, "osc.band_step_hz": 2e8})
    with pytest.raises(ValueError, match="ILCM models no coarse-band search"):
        config_from_dict(old)


def test_a_field_no_config_has_is_still_an_unknown_field():
    old = json.loads(json.dumps(OLD_ILCM))
    old["fields"]["osc.kvco"] = 1.0
    with pytest.raises(ValueError, match="has no form field for"):
        config_from_dict(old)


# -------------------------------------------------- an explicit edit
@pytest.mark.parametrize("name, path, value, why", [
    ("ilcm_250m_12g", "osc.gain", "5", "evaluates no tuning law"),
    ("ilcm_250m_12g", "osc.band_step_hz", "200M", "no coarse-band search"),
    ("adpll_100m_10p05g", "bb_jitter_rms_s", "200f", "no bang-bang detector"),
    ("adpll_100m_10p05g", "bb_meta_window_s", "50f", "no bang-bang detector"),
    ("adpll_bb_100m_10p05g", "osc.band_step_hz", "200M", "no coarse-band search"),
    ("mdll_150m_2p4g", "osc.band_step_hz", "200M", "no coarse-band search"),
    # the count is refused for the bank, not for a step the form cannot show
    ("adpll_100m_10p05g", "osc.n_bands", "2", "no coarse-band search"),
    ("mdll_150m_2p4g", "osc.n_bands", "2", "no coarse-band search"),
])
def test_an_edit_that_cannot_act_is_refused_with_the_reason(name, path, value, why):
    with pytest.raises(ValueError, match=f"{path} is not used by this") as e:
        make_pll(name, {path: value})
    assert why in str(e.value)
    # the phone's bridge hands the same sentence back in-band
    got = _bridge("analyze", preset=name, overrides={path: value})
    assert isinstance(got, str) and f"{path} is not used by this" in got and why in got


def test_the_cli_refuses_it_too(capsys):
    from pllsim.cli import main
    assert main(["analyze", "ilcm_250m_12g", "--set", "osc.gain=5"]) == 1
    err = capsys.readouterr().err
    assert "osc.gain is not used by this ILCMConfig" in err
    assert main(["analyze", "ilcm_250m_12g", "--set", "beta=0.5"]) == 0


def test_the_file_loader_is_the_only_way_past():
    pll = make_pll("ilcm_250m_12g")
    apply_overrides(pll.cfg, {"osc.gain": "5"}, from_file=True)
    assert pll.cfg.osc.gain == 5.0
    with pytest.raises(KeyError, match="unknown field osc.kvco"):
        apply_overrides(pll.cfg, {"osc.kvco": "5"}, from_file=True)


# ------------------------------------------------------------ the export
def _export_hash(pll, tmp_path, tag):
    from pllsim.export import export
    d = tmp_path / tag
    export(pll, d, name="x", n_golden=512, n_vectors=64)
    h = hashlib.sha256()
    files = sorted(f for f in d.rglob("*") if f.is_file())
    for f in files:
        h.update(f.relative_to(d).as_posix().encode())
        h.update(f.read_bytes())
    return h.hexdigest(), len(files)


@pytest.mark.parametrize("name, path, value", [
    ("ilcm_250m_12g", "osc.gain", "1.1"),
    ("ilcm_250m_12g", "osc.band_step_hz", "200M"),
    ("adpll_100m_10p05g", "bb_jitter_rms_s", "110f"),
    ("adpll_100m_10p05g", "bb_meta_window_s", "50f"),
    ("adpll_100m_10p05g", "osc.band_step_hz", "200M"),
    ("adpll_bb_100m_10p05g", "osc.band_step_hz", "200M"),
    ("mdll_150m_2p4g", "osc.band_step_hz", "200M"),
])
def test_the_export_does_not_read_them_either(name, path, value, tmp_path):
    """"Unused" covers the third reader: every exported file -- RTL, vectors,
    RNM top, golden table -- is byte-identical with the field set."""
    pll = make_pll(name)
    apply_overrides(pll.cfg, {path: value}, from_file=True)
    got, n = _export_hash(pll, tmp_path, "dialled")
    assert n > 5
    assert got == _export_hash(make_pll(name), tmp_path, "stock")[0]


# ----------------------------------------------------------- the corners
def test_a_corner_says_when_its_axis_scales_only_an_unread_field():
    ilcm = make_pll("ilcm_250m_12g")
    kv = Corner("kv", kvco=0.75)
    assert apply_corner(ilcm, kv).cfg.osc.gain == 0.75      # the config moves
    notes = corner_notes(ilcm, kv)
    assert len(notes) == 1 and notes[0].startswith(
        "kvco x0.75: scales osc.gain, which this architecture never reads")
    assert "ftl_f_lsb" in notes[0]
    # and no figure does: the row differs from nominal by that sentence alone
    a, b = corner_report(ilcm, [TT, kv])
    assert (a.jitter_fs, a.f_ugb_hz, a.peaking_db, a.notes) == \
        (b.jitter_fs, b.f_ugb_hz, b.peaking_db, b.notes)
    assert a.corner_notes == [] and b.corner_notes == notes


def test_the_corner_statement_is_only_for_that_case():
    kv = Corner("kv", kvco=0.75)
    for name, make in presets.ALL_PRESETS.items():
        said = [n for n in corner_notes(make(), kv) if n.startswith("kvco")]
        assert bool(said) == (type(make().cfg).__name__ == "ILCMConfig"), name
        assert corner_notes(make(), TT) == [], name
    # f0 also scales the band step, which the ADPLL does not read -- but it
    # scales osc.f0 too, which it does: not an axis that reached nothing
    assert not [n for n in corner_notes(make_pll("adpll_100m_10p05g"),
                                        Corner("f", f0=0.97))]
    # the MDLL reads osc.gain (its tuning DAC): the axis is real there
    assert not corner_notes(make_pll("mdll_150m_2p4g"), kv)
    assert sum(n.startswith("kvco") for n in
               corner_notes(make_pll("ilcm_250m_12g"), SS_HOT)) == 1


# ------------------------------------------------- the reference page
def test_what_no_form_reaches_has_a_reason_on_every_preset():
    for name, make in presets.ALL_PRESETS.items():
        cfg = make().cfg
        off = off_form_fields(cfg)
        assert set(unused_fields(cfg)) <= set(off), name
        assert not set(off) & {s.path for s in enumerate_fields(cfg)}, name
    cp = off_form_fields(make_pll("cppll_19p2m_4p8g").cfg)
    assert "LockDetectConfig(window_s" in cp["lock_detect"]
    assert "frac" in cp and "frac.dtc_lut_cal" not in cp      # integer-N
    assert "LUTCal(" in off_form_fields(
        make_pll("cppll_frac_38p4m_6g").cfg)["frac.dtc_lut_cal"]
    assert off_form_fields(make_pll("ilcm_250m_12g").cfg)["osc.gain"].startswith(
        "unused here: the ILCM evaluates no tuning law")
