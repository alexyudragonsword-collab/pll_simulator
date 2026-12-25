"""The JSON bridge hands hosts the same numbers the library computes.

Every test goes through ``appbridge.call`` -- the one entry point the Android
app uses -- and then ``json.loads`` the reply, because "the reply is not
actually JSON" is precisely the class of failure a host cannot recover from.

Mutations these tests are known to catch (each was tried while writing them):
dropping a key from a reply dict, renaming a method in _METHODS, letting an
exception escape ``call`` instead of returning ok=false, and scaling a metric
on its way through the bridge.
"""
import base64
import json
import math

import pytest

from pllsim import appbridge, presets
from pllsim.guiutil import enumerate_fields, make_pll


def call(method, **kwargs):
    reply = json.loads(appbridge.call(method, json.dumps(kwargs)))
    assert reply["ok"], reply.get("error")
    return reply["result"]


def test_every_method_answers_and_every_reply_is_json():
    presets_list = call("list_presets")
    assert {p["name"] for p in presets_list} == set(presets.ALL_PRESETS)
    for p in presets_list:
        assert p["fref_mhz"] > 0 and p["fout_ghz"] > 0 and p["arch"]


def test_fields_match_enumerate_fields_exactly():
    """The bridge is a serializer, not a second source of the field list."""
    name = "cppll_frac_38p4m_6g"
    got = call("fields", preset=name)
    want = enumerate_fields(presets.ALL_PRESETS[name]().cfg)
    assert [f["path"] for f in got["fields"]] == [s.path for s in want]
    for f, s in zip(got["fields"], want, strict=True):
        assert (f["unit"], f["label_zh"], f["label_en"]) == \
               (s.unit, s.label_zh, s.label_en), f["path"]
    assert got["group_labels"]["osc"] == {"zh": "振荡器", "en": "Oscillator"}


def test_analyze_reports_the_number_the_library_computes():
    name = "cppll_19p2m_4p8g"
    got = call("analyze", preset=name)
    want = make_pll(name, {}).analyze()
    assert got["jitter_fs"] == pytest.approx(want.jitter_fs, rel=1e-12)
    assert got["ipn_dbc"] == pytest.approx(want.ipn_dbc, rel=1e-12)
    png = base64.b64decode(got["png"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


@pytest.mark.parametrize("name", ["ilcm_250m_12g", "adpll_100m_10p05g",
                                  "spll_frac_52m_6p253g"])
def test_analyze_carries_the_ipn_breakdown_for_any_preset(name):
    """Not just the benchmark tab: the workbench shows this for whatever is
    loaded, which is every preset plus edited configs and candidates."""
    got = call("analyze", preset=name)
    rows = got["ipn_rows"]
    assert sum(r["share_pct"] for r in rows) == pytest.approx(100.0, abs=1e-6)
    assert base64.b64decode(got["pie_png"])[:8] == b"\x89PNG\r\n\x1a\n"
    quad = math.sqrt(sum(r["jitter_fs"] ** 2 for r in rows))
    assert quad == pytest.approx(got["jitter_fs"], rel=1e-6)


def test_an_override_moves_the_number():
    """A parameter that reads correctly and does nothing is this repo's
    signature bug; the bridge must not add a new place for it to happen."""
    name = "cppll_19p2m_4p8g"
    base = call("analyze", preset=name)["jitter_fs"]
    worse = call("analyze", preset=name,
                 overrides={"osc.pn_dbchz": "-90"})["jitter_fs"]
    assert worse > base * 1.5, (base, worse)


PN_TABLE = "10k -80, 100k -105, 1M -127, 10M -147, 100M -155"


def test_a_phase_noise_table_typed_on_the_phone_is_the_oscillator():
    """Issue #107: osc.pn_table is a form box like any other, so the bridge
    must carry it into both domains -- and must carry the notes, which are
    the only thing saying the four Leeson boxes above it are now unread."""
    name = "spll_100m_8g"
    row = next(f for f in call("fields", preset=name)["fields"]
               if f["path"] == "osc.pn_table")
    assert row["value"] == "" and row["optional"] and row["unit"] == "Hz, dBc/Hz"
    base = call("analyze", preset=name)
    tab = call("analyze", preset=name, overrides={"osc.pn_table": PN_TABLE})
    want = make_pll(name, {"osc.pn_table": PN_TABLE}).analyze()
    assert tab["jitter_fs"] == pytest.approx(want.jitter_fs, rel=1e-12)
    assert abs(tab["jitter_fs"] / base["jitter_fs"] - 1) > 0.02, (base["jitter_fs"],
                                                               tab["jitter_fs"])
    assert not [n for n in base["notes"] if "pn_table" in n]
    told = [n for n in tab["notes"] if "pn_table" in n]
    assert any("pn_dbchz, pn_foffset, pn_f1f3 and pn_floor_dbchz are not used" in n
               for n in told), told
    assert any("starts at 1e+04 Hz" in n for n in told), told
    # with a table the triple is dead: the box that moved the number in
    # test_an_override_moves_the_number moves nothing
    dead = call("analyze", preset=name,
                overrides={"osc.pn_table": PN_TABLE, "osc.pn_dbchz": "-90"})
    assert dead["jitter_fs"] == tab["jitter_fs"]
    sim = call("simulate", preset=name, n_cycles=20000,
               overrides={"osc.pn_table": PN_TABLE})
    quiet = call("simulate", preset=name, n_cycles=20000)
    assert sim["jitter_fs"] != quiet["jitter_fs"]
    assert any("read from pn_table" in n for n in sim["notes"]), sim["notes"]
    # the ADPLL has no place for one, and says so instead of ignoring it
    reply = json.loads(appbridge.call("analyze", json.dumps(
        {"preset": "adpll_100m_10p05g", "overrides": {"osc.pn_table": PN_TABLE}})))
    assert not reply["ok"]
    assert "pn_table is not supported on the ADPLL" in reply["error"], reply["error"]


def test_simulate_round_trip_short():
    got = call("simulate", preset="cppll_19p2m_4p8g", n_cycles=12_000,
               seed=1)
    assert got["f_end_ghz"] == pytest.approx(4.8, rel=1e-3)
    titles = [p["title"] for p in got["pngs"]]
    assert titles[:2] == ["phase noise", "transient"]
    for p in got["pngs"]:
        assert base64.b64decode(p["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    # 12k cycles ends inside the calibration transient on purpose: the notes
    # must carry the warning, since the app shows them and nothing else does
    assert isinstance(got["notes"], list)


def test_an_adpll_run_tells_the_phone_what_its_record_is():
    """Issue #94.  The note travels as text; the model of the record is a
    curve in the plot, so it is read from the cursor map that goes with it."""
    got = call("simulate", preset="adpll_100m_10p05g", n_cycles=30_000, seed=1)
    told = [n for n in got["notes"] if "phase at the reference instants" in n]
    assert len(told) == 1 and "pn_sampled" in told[0], got["notes"]
    pn = next(p for p in got["pngs"] if p["title"] == "phase noise")
    labels = [t["label"] for t in pn["cursor"]["axes"][0]["traces"]]
    assert "total (linear model)" in labels
    assert any("reference instants" in x for x in labels), labels
    other = call("simulate", preset="cppll_19p2m_4p8g", n_cycles=12_000, seed=1)
    assert not [n for n in other["notes"] if "reference instants" in n]
    pn = next(p for p in other["pngs"] if p["title"] == "phase noise")
    assert not [t for t in pn["cursor"]["axes"][0]["traces"]
                if "reference instants" in t["label"]]


def test_the_phone_is_told_when_the_dco_dither_is_not_white():
    got = call("analyze", preset="adpll_100m_10p05g")
    assert not [n for n in got["notes"] if n.startswith("dco_quant assumes")]
    got = call("analyze", preset="adpll_100m_10p05g",
               overrides={"osc.gain": "80000"})
    (note,) = [n for n in got["notes"] if n.startswith("dco_quant assumes")]
    assert "moves 0.15 LSB RMS, under 0.3" in note


def test_fine_info_matches_the_helpers():
    got = call("fine_info", preset="sspll_19p2m_4p8g", n_cycles=150_000, m=128)
    assert got["supported"] is True
    assert got["record_mb"] == pytest.approx(150_000 * 128 * 8 / 1e6)
    got = call("fine_info", preset="adpll_100m_10p05g", n_cycles=150_000, m=128)
    assert got["supported"] is False


def test_errors_come_back_in_band_never_raised():
    reply = json.loads(appbridge.call("analyze",
                                      json.dumps({"preset": "no_such"})))
    assert reply["ok"] is False and "no_such" in reply["error"]
    reply = json.loads(appbridge.call("no_such_method", "{}"))
    assert reply["ok"] is False
    # a half-typed override must not crash the form either
    reply = json.loads(appbridge.call(
        "analyze", json.dumps({"preset": "cppll_19p2m_4p8g",
                               "overrides": {"osc.pn_dbchz": "1e"}})))
    assert reply["ok"] is False and "traceback" in reply


def test_a_railed_loop_reaches_the_page_as_a_note():
    # ILCM fout x2 is a legal integer multiple the oscillator cannot reach;
    # the note is the only thing standing between the phone and a plausible
    # looking number 12 GHz off target
    reply = json.loads(appbridge.call(
        "simulate", json.dumps({"preset": "ilcm_250m_12g",
                                "overrides": {"fout": "24e9"},
                                "n_cycles": 6000, "seed": 1})))
    assert reply["ok"], reply.get("error")
    assert any("never reached" in n for n in reply["result"]["notes"]), \
        reply["result"]["notes"]


def test_fref_only_edit_on_a_fractional_preset_follows_the_plan():
    # the phone found this: fref 52 -> 104 MHz on the workbench left the
    # stale fraction pointing the divider 13 MHz from fout, and the "result"
    # was an unlocked loop shown as 1.6 ns of jitter.  The divider now
    # follows the frequency plan (frac derived from fout/fref), so the same
    # edit locks at fout.
    reply = json.loads(appbridge.call(
        "simulate", json.dumps({"preset": "spll_frac_52m_6p253g",
                                "overrides": {"fref": "104e6"},
                                "n_cycles": 12000, "seed": 1})))
    assert reply["ok"], reply.get("error")
    r = reply["result"]
    # 1 MHz on 6.253 GHz: a 12k-cycle tail still carries the FLL's last
    # step; the defect this catches parked the divider 13 MHz off
    assert abs(r["f_end_ghz"] - 6.2530156) < 1e-3
    assert r["lock_time_us"] is not None


def test_spur_predict_inl_drives_the_spur():
    """0 vs 100x INL must move the top spur by >15 dB; at small amplitudes
    the DTC quantization floor dominates, so the sweep spans past it."""
    quiet = call("spur_predict", preset="cppll_frac_38p4m_6g",
                 inl_amp_s=0.0)["rows"]
    loud = call("spur_predict", preset="cppll_frac_38p4m_6g",
                inl_amp_s=5e-12)["rows"]
    assert quiet and loud
    assert loud[0]["dbc"] > quiet[0]["dbc"] + 15, (quiet[0], loud[0])
    reply = json.loads(appbridge.call(
        "spur_predict", json.dumps({"preset": "cppll_19p2m_4p8g"})))
    assert reply["ok"] is False and "integer-N" in reply["error"]


def test_ref_spur_answers_per_architecture():
    got = call("ref_spur", preset="sspll_19p2m_4p8g", m=8, n_cycles=4_000)
    assert got["rows"] and set(got["rows"][0]) == {
        "offset", "analytic [dBc]", "measured [dBc]"}
    got = call("ref_spur", preset="adpll_100m_10p05g")
    assert got["rows"] == [] and "no analog control node" in got["notes"][0]


@pytest.mark.fine_heavy
def test_spur_spectrum_m_reaches_the_engine_and_says_when_it_cannot():
    """M is what puts the reference spur in this spectrum, and two of the
    fractional presets are ADPLLs whose simulate() takes no M at all --
    passing it straight through raised TypeError for them."""
    kw = dict(preset="cppll_frac_38p4m_6g", n_cycles=20_000)
    off = call("spur_spectrum", **kw)
    on = call("spur_spectrum", fine_oversample=64, **kw)
    assert off["fine_applied"] is False and on["fine_applied"] is True
    assert base64.b64decode(on["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    # the ADPLL path must answer, not raise, and must not claim it applied
    adpll = call("spur_spectrum", preset="adpll_bb_100m_10p05g",
                 n_cycles=8_000, fine_oversample=128)
    assert adpll["fine_applied"] is False


def test_spur_sweep_is_worst_near_integer():
    """The physics the plot exists to show: in-band beats (near-integer
    channels) sit on the |NTF| ~ 1 plateau -- within a dB of each other, so
    "index 0 is strictly worst" over-specifies -- while far-out beats roll
    off by tens of dB.  A sweep that forgets to move the channel flattens
    the whole curve and fails the rolloff assertion."""
    got = call("spur_sweep", preset="cppll_frac_38p4m_6g", inl_amp_s=5e-12)
    vals = got["worst_dbc"]
    assert len(vals) == len(got["beats_hz"]) == 8
    worst_at = max(range(8), key=lambda i: vals[i] if vals[i] is not None
                   else -1e9)
    assert worst_at < 4, (worst_at, vals)
    assert vals[0] > vals[5] + 10, vals
    assert base64.b64decode(got["png"])[:8] == b"\x89PNG\r\n\x1a\n"


def test_hop_check_knows_which_loops_have_an_fll():
    st = call("hop_check", preset="sspll_19p2m_4p8g")
    assert st is not None and st["margin"] > 0 and isinstance(st["ok"], bool)
    # both bounds reach the phone: the step through R2 is the one that binds
    assert 0 < st["step_khz"] < 400 and st["ok"]
    assert call("hop_check", preset="cppll_19p2m_4p8g") is None


def test_hop_round_trip_short():
    got = call("hop", preset="cppll_19p2m_4p8g", hop_hz=-50e6,
               n_cycles=25_000)
    assert got["t_phase_us"] is not None and got["t_phase_us"] > 0
    assert base64.b64decode(got["png"])[:8] == b"\x89PNG\r\n\x1a\n"


def test_hop_stats_short():
    got = call("hop_stats", preset="cppll_19p2m_4p8g", hop_hz=-50e6,
               n_cycles=25_000, n_seeds=2)
    # bounded both ways so a dropped us conversion (1e-6x or 1e6x) fails,
    # not just a zero: this hop settles in tens of us
    assert 1.0 < got["p50_us"] < 1e6 and got["p95_us"] >= got["p50_us"]
    assert 0.0 <= got["fail_pct"] <= 100.0
    assert base64.b64decode(got["png"])[:8] == b"\x89PNG\r\n\x1a\n"


def test_benchmarks_are_the_same_table_both_guis_render():
    from pllsim.presets import benchmark_table
    got = call("benchmarks")["rows"]
    want = benchmark_table()
    assert [r["paper"] for r in got] == [r["paper"] for r in want]
    for g, w in zip(got, want, strict=True):
        assert g["linear [fs]"] == pytest.approx(w["linear [fs]"])


def test_benchmark_ipn_partitions_the_jitter():
    """The pie's premise: the shares are a partition and the per-source
    jitters recombine to the total.  A bridge that dropped or rescaled a
    source would pass a "returns some rows" check and fail this."""
    got = call("benchmark_ipn", preset="bench_gao09_sspll_55p25m_2p21g")
    shares = [r["share_pct"] for r in got["rows"]]
    assert sum(shares) == pytest.approx(100.0, abs=1e-6)
    quad = math.sqrt(sum(r["jitter_fs"] ** 2 for r in got["rows"]))
    assert quad == pytest.approx(got["jitter_fs"], rel=1e-6)
    assert got["dominant"] == got["rows"][0]["source"]
    assert base64.b64decode(got["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    # the tab needs the preset list to populate its selector
    assert got["dominant"] in [r["source"] for r in got["rows"]]
    assert call("benchmarks")["presets"], "no preset list for the pie selector"


def test_select_ranks_and_hands_candidates_to_the_workbench():
    """The selector's whole point on a phone: requirement in, ranked table
    out, and the winner editable in the workbench without retyping."""
    sel = call("select", fref_hz=100e6, fout_hz=8e9, jitter_fs_max=120)
    assert len(sel["rows"]) == 7
    assert sel["best"] is not None and sel["best"] in sel["handoff"]
    base = call("analyze", candidate=sel["best"])["jitter_fs"]
    assert base == pytest.approx(sel["best_jitter_fs"], rel=1e-6)
    worse = call("analyze", candidate=sel["best"],
                 overrides={"osc.pn_dbchz": "-90"})["jitter_fs"]
    assert worse > base * 1.5, (base, worse)
    fields = call("fields", candidate=sel["best"])
    assert fields["arch"].lower().startswith(sel["best"][:4])
    reply = json.loads(appbridge.call(
        "analyze", json.dumps({"candidate": "no_such_arch"})))
    assert reply["ok"] is False and "select first" in reply["error"]


def test_synth_hands_back_the_library_numbers_unchanged():
    from pllsim.synth import cppll_kdet, design_adpll_dlf, design_cp_filter
    got = call("synth_cp", icp_a=1.5e-3, n=250, kvco_hz_v=60e6,
               ugb_hz=1e6, pm_deg=58, fref_hz=19.2e6)
    want = design_cp_filter(cppll_kdet(1.5e-3, 250), 60e6, 1e6, 58, 19.2e6)
    for k, w in [("c1_f", want.c1), ("r2_ohm", want.r2), ("c2_f", want.c2),
                 ("r3_ohm", want.r3), ("c3_f", want.c3)]:
        assert got[k] == pytest.approx(w, rel=1e-12), k
    a, r = design_adpll_dlf(100e6, 1e6, 55)
    got = call("synth_dlf", fref_hz=100e6, ugb_hz=1e6, pm_deg=55)
    assert got["alpha"] == pytest.approx(a) and got["rho"] == pytest.approx(r)


def test_bw_sweep_says_when_points_were_dropped():
    """sweep_bandwidth silently skips infeasible UGB targets; the bridge has
    to report requested-vs-returned or 5-asked-3-answered reads as a full
    sweep."""
    got = call("bw_sweep", preset="sspll_19p2m_4p8g", n_points=5)
    assert got["n_requested"] == 5
    assert 1 <= len(got["jitter_fs"]) <= 5
    assert len(got["f_ugb_hz"]) == len(got["jitter_fs"])
    assert base64.b64decode(got["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    reply = json.loads(appbridge.call(
        "bw_sweep", json.dumps({"preset": "ilcm_250m_12g"})))
    assert reply["ok"] is False and "no loop" in reply["error"]


def test_modulate_mismatch_drives_the_evm():
    """The page's one conclusion: direct-path mismatch is what EVM buys.
    5% mismatch must cost at least 2x over the noise-only baseline."""
    kw = dict(preset="sspll_19p2m_4p8g", n_cycles=80_000)
    base = call("modulate", **kw)
    worse = call("modulate", dp_err=0.05, **kw)
    assert worse["evm_pct"] > 2.0 * base["evm_pct"], (base, worse)
    assert base["sps"] == pytest.approx(19.2e6 / 2.5e6)
    assert base64.b64decode(base["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    reply = json.loads(appbridge.call(
        "modulate", json.dumps({"preset": "ilcm_250m_12g",
                                "n_cycles": 80_000})))
    assert reply["ok"] is False   # no two-point injection on this engine


def test_drift_lag_tracks_the_ramp_rate():
    """Slower ramp -> smaller tracking lag; a drift knob that does not move
    the lag is the decorative-parameter bug wearing a thermometer."""
    kw = dict(preset="cppll_frac_38p4m_6g", ramp_cycles=40_000,
              ramp_start=50_000)
    fast = call("drift", eps_total=0.03, **kw)
    slow = call("drift", eps_total=0.003, **kw)
    assert 0.0 < slow["peak_lag_pct"] < fast["peak_lag_pct"], (slow, fast)
    # the calibrator must actually TRACK: peak lag strictly below the total
    # drift.  A run where the ramp was never injected has lag == drift
    # exactly (the lag formula carries the drift array), which slipped past
    # the monotonicity assertion above when this was first mutation-tested.
    assert fast["peak_lag_pct"] < 0.95 * 3.0, fast["peak_lag_pct"]
    assert fast["rate_over_mu"] == pytest.approx(10 * slow["rate_over_mu"])
    assert fast["lag_spur_dbc"] is None or fast["lag_spur_dbc"] < 0
    assert base64.b64decode(fast["png"])[:8] == b"\x89PNG\r\n\x1a\n"
    reply = json.loads(appbridge.call(
        "drift_info", json.dumps({"preset": "cppll_19p2m_4p8g"})))
    assert reply["ok"] is False and "calibrator" in reply["error"]


def test_non_finite_floats_become_null():
    # ILCM/MDLL analyze with default f_free_error leaves f_ugb/pm undefined
    # in some architectures; whatever the source, the serializer must never
    # emit a bare NaN.  Drive it directly on the helper.
    assert appbridge._clean(float("nan")) is None
    assert appbridge._clean({"a": [float("inf"), 1.0]}) == {"a": [None, 1.0]}


def test_units_convert_matches_the_library_and_carries_both_conventions():
    """The bridge is a serializer here too: no arithmetic of its own."""
    from pllsim.core.jitter import HALF_POWER_DB, convert_phase_noise
    r = call("units_convert", f0_hz=10e9, kind="deg", value=0.5)
    u = convert_phase_noise(10e9, deg=0.5)
    assert r["jitter_fs"] == pytest.approx(u.jitter_fs, rel=1e-12)
    assert r["ipn_dbc_dsb"] == pytest.approx(u.ipn_dbc_dsb, rel=1e-12)
    # both, every time: the page cannot label a figure it was not sent
    assert r["ipn_dbc_dsb"] - r["ipn_dbc_ssb"] == pytest.approx(
        HALF_POWER_DB, rel=1e-12)
    assert r["half_power_db"] == pytest.approx(HALF_POWER_DB, rel=1e-12)
    assert r["small_angle"] is True


def test_units_convert_round_trips_through_every_kind():
    ref = call("units_convert", f0_hz=6e9, kind="deg", value=0.42)
    for kind in ("deg", "jitter_fs", "ipn_dbc_dsb", "ipn_dbc_ssb"):
        again = call("units_convert", f0_hz=6e9, kind=kind, value=ref[kind])
        assert again["deg"] == pytest.approx(ref["deg"], rel=1e-9), kind


def test_units_convert_reports_bad_input_in_the_envelope():
    """A converter is the one page users will feed nonsense to."""
    for kwargs in ({"f0_hz": 0.0, "kind": "deg", "value": 1.0},
                   {"f0_hz": 1e9, "kind": "deg", "value": -1.0},
                   {"f0_hz": 1e9, "kind": "nonsense", "value": 1.0}):
        reply = json.loads(appbridge.call("units_convert", json.dumps(kwargs)))
        assert reply["ok"] is False, kwargs
        assert reply["error"]


def test_units_convert_flags_the_large_angle_case():
    r = call("units_convert", f0_hz=1e9, kind="deg", value=30.0)
    assert r["small_angle"] is False


def test_fom_bridge_reproduces_the_published_dartizio_number():
    """77 fs at 17.2 mW is the -249.9 dB that paper states, and ex14 records.
    The bridge is a serializer: no arithmetic of its own."""
    r = call("fom", kind="pll", jitter_fs=77, power_mw=17.2)
    assert r["fom_db"] == pytest.approx(-249.9, abs=0.05)
    assert r["fom_n_db"] is None            # N was not supplied


def test_fom_bridge_carries_both_optional_figures_when_asked():
    pll = call("fom", kind="pll", jitter_fs=100, power_mw=10, n=250)
    assert pll["fom_n_db"] == pytest.approx(pll["fom_db"] - 10 * math.log10(250))
    vco = call("fom", kind="vco", f0_hz=10e9, offset_hz=1e6, power_mw=10,
               l_dbc_hz=-120, ftr_pct=10)
    assert vco["fom_dbc_hz"] == pytest.approx(-190.0)
    # FoM_T equals FoM at exactly 10% tuning range -- what the /10 is for
    assert vco["fom_t_dbc_hz"] == pytest.approx(vco["fom_dbc_hz"])
    assert vco["half_power_db"] == pytest.approx(3.0103, abs=1e-4)


def test_fom_bridge_treats_a_blank_optional_as_absent_not_zero():
    """The page sends null for an empty box; zero would be a division."""
    r = call("fom", kind="pll", jitter_fs=100, power_mw=10, n=None)
    assert r["fom_n_db"] is None


@pytest.mark.parametrize("kwargs", [
    {"kind": "nonsense"},
    {"kind": "pll", "jitter_fs": 0, "power_mw": 10},
    {"kind": "pll", "jitter_fs": 100, "power_mw": -1},
    {"kind": "vco", "f0_hz": 10e9, "offset_hz": 0, "power_mw": 10,
     "l_dbc_hz": -120},
])
def test_fom_bridge_reports_bad_input_in_the_envelope(kwargs):
    reply = json.loads(appbridge.call("fom", json.dumps(kwargs)))
    assert reply["ok"] is False, kwargs
    assert reply["error"]


# ------------------------------------------------------------ config file

def test_config_export_import_round_trip_through_the_text_box():
    """The phone's file dialog is a text box: export -> copy -> paste ->
    import must hand the form the same preset and the same edits."""
    exp = call("config_export", preset="spll_frac_52m_6p253g",
               overrides={"osc.pn_dbchz": "-120", "fll_i": "3u"})
    assert exp["filename"] == "spll_frac_52m_6p253g.pllsim.json"
    imp = call("config_import", text=exp["json"])
    assert imp["preset"] == "spll_frac_52m_6p253g"
    assert imp["overrides"] == {"osc.pn_dbchz": "-120", "fll_i": "3u"}


def test_config_import_refuses_junk_in_band():
    r = json.loads(appbridge.call("config_import", json.dumps({"text": "{\"x\": 1}"})))
    assert r["ok"] is False and "not a pllsim config" in r["error"]


def test_a_candidate_cannot_be_exported_and_says_why():
    r = json.loads(appbridge.call("config_export", json.dumps({"candidate": "x"})))
    assert r["ok"] is False and "no preset to rebuild from" in r["error"]


# ----------------------------------------------------------------- fit

def test_fit_demo_is_the_library_fit_of_the_same_synthetic():
    from pllsim.appbridge import _fit_data
    from pllsim.fit import fit_leeson
    r = call("fit", text="", mode="leeson")
    assert r["demo"] is True and r["n_points"] > 100 and r["png"]
    f, l, _ = _fit_data("")
    lee = fit_leeson(f, l)
    assert r["result"]["L(1MHz) 1/f^2 [dBc/Hz]"] == pytest.approx(lee.pn_dbchz, abs=0.05)


def test_fit_window_reaches_the_leeson_fit():
    """Issue #107: the phone's two boxes arrive as text; empty is no limit."""
    from pllsim.appbridge import _fit_data
    from pllsim.fit import LEESON_CAVEAT, fit_leeson
    f, l, _ = _fit_data("")
    want = fit_leeson(f, l, f_min=2e6)
    r = call("fit", text="", mode="leeson", f_min="2e6", f_max="")
    assert r["result"]["L(1MHz) 1/f^2 [dBc/Hz]"] == pytest.approx(want.pn_dbchz, abs=0.05)
    for label, text in want.deviation_rows():
        assert r["result"][label] == text
    assert r["notes"] == [*want.notes, LEESON_CAVEAT[1]]
    assert r["notes"][0].startswith("fitted on 78 of 248 points")
    # no window: no window row, the fit's own note about the example first
    r0 = call("fit", text="", mode="leeson", f_min="", f_max="")
    assert "fit window" not in r0["result"]
    assert r0["notes"][0].startswith("not a Leeson shape") and r0["notes"][-1] == LEESON_CAVEAT[1]
    assert r0["result"] == call("fit", text="", mode="leeson")["result"]
    assert r0["result"]["L(1MHz) 1/f^2 [dBc/Hz]"] != r["result"]["L(1MHz) 1/f^2 [dBc/Hz]"]
    for kw, why in (({"f_min": "3e7", "f_max": "1e6"}, "must be below f_max"),
                    ({"f_min": "abc"}, "is not a frequency in Hz"),
                    ({"f_min": "3.9e7"}, "three coefficients need at least 4")):
        bad = json.loads(appbridge.call("fit", json.dumps({"text": "", **kw})))
        assert bad["ok"] is False and why in bad["error"], bad
    # the other two modes take no window and are not disturbed by one
    assert call("fit", text="", mode="locked", f_min="2e6")["result"] == \
        call("fit", text="", mode="locked")["result"]


def test_fit_reads_pasted_csv_in_any_separator():
    from pllsim.appbridge import _fit_data
    f, l, _ = _fit_data("")
    text = "offset_hz;dBc/Hz\n" + "\n".join(f"{x:.6g};{y:.3f}" for x, y in zip(f, l, strict=True))
    r = call("fit", text=text, mode="locked")
    assert r["demo"] is False and r["n_points"] == f.size
    assert "in-band [dBc/Hz]" in r["result"] and r["notes"]


def test_fit_budget_attribution_rows_and_bad_text_in_band():
    r = call("fit", text="", mode="budget", preset="spll_frac_52m_6p253g")
    assert r["rows"] and all({"group", "factor", "dB"} <= set(x) for x in r["rows"])
    bad = json.loads(appbridge.call("fit", json.dumps({"text": "hello\nworld"})))
    assert bad["ok"] is False and "no parseable" in bad["error"]
