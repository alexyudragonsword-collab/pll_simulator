"""A renamed preset answers to its old name everywhere a name is taken.

The two ADPLL presets were ``adpll_100m_10g`` and ``adpll_bb_100m_10g`` and
are 10.0503 GHz (dial audit, finding INV).  They are ``..._10p05g`` now.
Config files, scripts and command lines written before carry the old names,
so those keep working -- and nothing this version writes or lists uses one.

Each entry point is driven with the old name rather than trusted to share a
helper: the config file, the command line, the phone bridge and the Python
API each check a name in their own place.
"""
import json

import pytest

from pllsim import appbridge, presets
from pllsim.cli import main
from pllsim.guiutil import (
    config_from_json,
    config_to_dict,
    config_to_json,
    frac_presets,
    make_pll,
)
from pllsim.modulation import two_point_presets
from pllsim.synth import sweepable_presets

OLD_NEW = [("adpll_100m_10g", "adpll_100m_10p05g"),
           ("adpll_bb_100m_10g", "adpll_bb_100m_10p05g")]

#: written by pllsim 0.9.6 (main at 18e5daa) for the bang-bang ADPLL, with one
#: edit typed into the form first: bb_jitter_rms_s 200 fs -> 150 fs.  It also
#: carries the band-bank fields the forms have hidden since.
OLD_FILE = (
    '{"format": "pllsim-config/1", "pllsim": "0.9.6", "preset": "adpll_bb_100m_10g", '
    '"arch": "ADPLL", "fields": {"fref": 100000000.0, "fout": 10050300000.0, '
    '"osc.f0": 10000000000.0, "osc.gain": 20000.0, "osc.pn_dbchz": -112.0, '
    '"osc.pn_foffset": 1000000.0, "osc.pn_f1f3": 400000.0, '
    '"osc.pn_floor_dbchz": -150.0, "osc.nl1": 0.0, "osc.nl2": 0.0, '
    '"osc.pushing_hz_v": 0.0, "osc.band_step_hz": 0.0, "osc.n_bands": 1, '
    '"osc.v_min": null, "osc.v_max": null, "osc.pull_lock_range_hz": 0.0, '
    '"osc.pull_offset_hz": 0.0, "dlf.alpha": 2.0, "dlf.rho": 0.015625, '
    '"dlf.iir_lambdas": [], "mode": "dtc_bbpd", "dco_dither_order": 1, '
    '"ref_pn_dbchz": -158.0, "ref_pn_fc": 20000.0, "kdco_est_error": 0.0, '
    '"frac.mash_order": 2, "frac.bits": 24, "frac.dtc.t_res": 2.5e-13, '
    '"frac.dtc.n_bits": 12, "frac.dtc.inl_poly": [], "frac.dtc.inl_sin": [], '
    '"frac.dtc.jitter_rms_s": 5e-14, "frac.dtc.gain_error_residual": 0.01, '
    '"frac.dtc_cal.mu": 1e-05, "frac.dtc_cal.gear_shift_n": 100000, '
    '"frac.dtc_cal.mu_final": 1e-06, "bb_jitter_rms_s": 1.5e-13, '
    '"bb_meta_window_s": 0.0, "div_pn_dbchz": -160.0, "div_pn_fc": 100000.0, '
    '"int_band": [1000.0, 100000.0]}}')


def _bridge(method, **args):
    r = json.loads(appbridge.call(method, json.dumps(args)))
    return r["ok"], r.get("result"), r.get("error", "")


def _run(capsys, *argv):
    rc = main(list(argv))
    out = capsys.readouterr()
    return rc, out.out, out.err


# ------------------------------------------------------------ the table

def test_the_alias_table_is_well_formed():
    assert dict(OLD_NEW) == presets.PRESET_ALIASES
    listed = list(presets.ALL_PRESETS)
    for old, new in presets.PRESET_ALIASES.items():
        assert new in listed, new               # points at a preset that exists
        assert old not in listed, old           # and is listed nowhere itself
        assert new not in presets.PRESET_ALIASES    # no chains
    assert len(listed) == len(set(listed)) == len(presets.ALL_PRESETS)
    assert list(presets.ALL_PRESETS.keys()) == listed
    assert [n for n, _f in presets.ALL_PRESETS.items()] == listed


@pytest.mark.parametrize("old,new", OLD_NEW)
def test_every_way_of_looking_a_name_up_takes_the_old_one(old, new):
    table = presets.ALL_PRESETS
    assert table[old] is table[new]
    assert old in table and new in table
    assert table.get(old) is table[new]
    assert getattr(presets, old) is getattr(presets, new)     # presets.adpll_100m_10g()
    assert presets.canonical_name(old) == new == presets.canonical_name(new)


def test_a_name_that_never_existed_is_still_unknown():
    table = presets.ALL_PRESETS
    for bad in ("adpll_100m_10", "adpll_100m_10gg", "ADPLL_100M_10G", "", None, 3):
        assert bad not in table, bad
        assert table.get(bad) is None and table.get(bad, 7) == 7
        with pytest.raises(KeyError):
            table[bad]
        assert presets.canonical_name(bad) == bad
    assert not hasattr(presets, "adpll_100m_10gg")


@pytest.mark.parametrize("old,new", OLD_NEW)
def test_the_old_name_builds_the_same_pll(old, new):
    a, b = make_pll(old), make_pll(new)
    assert type(a) is type(b)
    assert config_to_dict(a, old) == config_to_dict(b, new)
    assert a.analyze().jitter_fs == b.analyze().jitter_fs
    assert abs(a.cfg.fout - 10.0503e9) < 1.0        # what the new name says
    # edits ride along as they do on any preset
    assert (make_pll(old, {"ref_pn_dbchz": "-150"}).analyze().jitter_fs
            == make_pll(new, {"ref_pn_dbchz": "-150"}).analyze().jitter_fs)


def test_lists_a_user_picks_from_hold_current_names_only():
    old = set(presets.PRESET_ALIASES)
    for names in (list(presets.ALL_PRESETS), frac_presets(), sweepable_presets(),
                  two_point_presets(), [b["preset"] for b in presets.BENCHMARKS]):
        assert not old & set(names), names
    assert "adpll_bb_100m_10p05g" in frac_presets()
    assert "adpll_100m_10p05g" in two_point_presets()
    ok, rows, err = _bridge("list_presets")
    assert ok, err
    assert [r["name"] for r in rows] == list(presets.ALL_PRESETS)


# ---------------------------------------------------------- config files

def test_a_config_file_naming_the_old_preset_loads_under_the_new_name():
    pll, name = config_from_json(OLD_FILE)
    assert name == "adpll_bb_100m_10p05g"       # a form selects by this
    assert pll.cfg.bb_jitter_rms_s == 1.5e-13 and pll.cfg.int_band == (1e3, 1e5)
    want = make_pll("adpll_bb_100m_10p05g", {"bb_jitter_rms_s": "150f",
                                             "int_band": "1k, 100k"})
    assert pll.analyze().jitter_fs == want.analyze().jitter_fs
    # written back, the file names the preset as it is called now
    again = json.loads(config_to_json(pll, name))
    assert again["preset"] == "adpll_bb_100m_10p05g"
    assert config_from_json(json.dumps(again))[1] == "adpll_bb_100m_10p05g"


def test_writing_a_config_under_the_old_name_writes_the_new_one():
    pll = presets.adpll_100m_10g()
    assert config_to_dict(pll, "adpll_100m_10g")["preset"] == "adpll_100m_10p05g"


def test_a_config_file_naming_no_preset_is_still_refused():
    d = json.loads(OLD_FILE)
    for bad in ("adpll_bb_100m_10", None, 7, ["adpll_bb_100m_10g"]):
        with pytest.raises(ValueError, match="unknown preset"):
            config_from_json(json.dumps({**d, "preset": bad}))
    # an alias does not launder the architecture check
    with pytest.raises(ValueError, match="arch"):
        config_from_json(json.dumps({**d, "arch": "CPPLL"}))


# ------------------------------------------------------- the command line

@pytest.mark.parametrize("old,new", OLD_NEW)
def test_cli_takes_the_old_name_and_prints_the_new(capsys, old, new):
    rc, out, _ = _run(capsys, "analyze", old, "--json")
    assert rc == 0
    got = json.loads(out)
    rc, out, _ = _run(capsys, "analyze", new, "--json")
    assert rc == 0 and got == json.loads(out)
    assert got["jitter_fs"] == make_pll(new).analyze().jitter_fs
    rc, out, _ = _run(capsys, "config", old, "--json")
    assert rc == 0 and json.loads(out)["preset"] == new
    # the line a person reads names what they asked for by its current name
    rc, out, _ = _run(capsys, "analyze", old)
    assert rc == 0 and out.startswith(new + " [ADPLL]: jitter ")
    rc, out, _ = _run(capsys, "corners", old, "--json")
    assert rc == 0 and json.loads(out)["preset"] == new


def test_cli_lists_current_names_and_refuses_unknown_ones(capsys):
    rc, out, _ = _run(capsys, "presets", "--json")
    assert rc == 0
    assert [r["preset"] for r in json.loads(out)] == list(presets.ALL_PRESETS)
    with pytest.raises(SystemExit, match="unknown preset"):
        main(["analyze", "adpll_100m_10"])


def test_cli_loads_an_old_config_file(capsys, tmp_path):
    f = tmp_path / "old.pllsim.json"
    f.write_text(OLD_FILE, encoding="utf-8")
    rc, out, _ = _run(capsys, "analyze", "--config", str(f), "--json")
    assert rc == 0
    assert json.loads(out)["jitter_fs"] == config_from_json(OLD_FILE)[0].analyze().jitter_fs
    rc, out, _ = _run(capsys, "config", "--config", str(f), "--json")
    assert rc == 0 and json.loads(out)["preset"] == "adpll_bb_100m_10p05g"


def test_cli_export_writes_under_the_current_name(capsys, tmp_path):
    rc, _out, _ = _run(capsys, "export", "adpll_100m_10g", "--out", str(tmp_path))
    assert rc == 0
    assert [p.name for p in tmp_path.iterdir()] == ["adpll_100m_10p05g"]


# ------------------------------------------------------- the phone bridge

@pytest.mark.parametrize("old,new", OLD_NEW)
def test_bridge_takes_the_old_name(old, new):
    ok, a, err = _bridge("fields", preset=old)
    assert ok, err
    assert a == _bridge("fields", preset=new)[1]
    ok, a, err = _bridge("analyze", preset=old, overrides={"ref_pn_dbchz": "-150"})
    assert ok, err
    b = _bridge("analyze", preset=new, overrides={"ref_pn_dbchz": "-150"})[1]
    assert a["jitter_fs"] == b["jitter_fs"]


def test_a_bridge_method_that_checks_a_derived_list_takes_it_too():
    """bw_sweep checks its preset against sweepable_presets() -- current
    names -- before it looks anything up, so the table accepting the old
    name is not enough there: it answered "has no loop retune_loop() can
    re-synthesize (ILCM/MDLL have no loop filter)" for an ADPLL.  The name
    is resolved once at dispatch; the plot's title carries the current one."""
    args = dict(lo_hz=5e5, hi_hz=1.5e6, n_points=2)
    ok, a, err = _bridge("bw_sweep", preset="adpll_100m_10g", **args)
    assert ok, err
    b = _bridge("bw_sweep", preset="adpll_100m_10p05g", **args)[1]
    assert a["jitter_fs"] == b["jitter_fs"] and len(a["jitter_fs"]) == 2
    assert a["png"] == b["png"]                  # same title, same curve
    ok, _r, err = _bridge("bw_sweep", preset="adpll_100m_10", **args)
    assert not ok and "adpll_100m_10 " in err
    # the spur page goes through make_pll, which the table covers
    ok, a, err = _bridge("spur_predict", preset="adpll_bb_100m_10g")
    assert ok, err
    assert a == _bridge("spur_predict", preset="adpll_bb_100m_10p05g")[1]


def test_bridge_config_import_returns_a_name_the_page_can_select():
    """The page does `$("preset").value = r.preset`; a name its <select> does
    not list would leave it blank with the old form underneath."""
    ok, r, err = _bridge("config_import", text=OLD_FILE)
    assert ok, err
    assert r["preset"] == "adpll_bb_100m_10p05g"
    assert r["preset"] in [p["name"] for p in _bridge("list_presets")[1]]
    assert r["overrides"] == {"bb_jitter_rms_s": "150f", "int_band": "1k, 100k"}
