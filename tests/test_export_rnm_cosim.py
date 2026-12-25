"""The exported RNM tops, compiled and run against their golden tables.

Until 2026-12 nothing in this repository put a generated RNM top through a
Verilog compiler.  ``test_export_elaborate.py`` reads the text with regexes,
and the self-checking testbench every export ships was only ever run by
whoever had a Cadence licence.  The first time one was compiled here (to
check an edit of two lines), it did not compile, and behind that:

* every top with a MASH used ``frac_word`` where the parameter is
  ``FRAC_WORD`` -- 7 of 18 presets did not elaborate;
* the loop-filter input vector was exported as ``Ad @ b`` and then applied
  *before* the state transition, so the charge went through ``Ad`` twice --
  every CPPLL, SSPLL and SPLL top differed from its table from cycle 0;
* ``code = <real>;`` rounds in Verilog; the TDC golden truncates, and the DTC
  line added 0.5 first and so rounded twice -- one code high half the time;
* three of the four tops with a DTC hard-coded its INL to zero, none carried
  the polynomial INL, and none of the analog tops carried the coarse band
  or the control-voltage rails the golden engine applies -- which itself
  evaluated the law in band 0 after initialising for the centre band.

So this file does what the README of every export tells the user to do:
compile the top with the testbench and compare all golden columns on every
cycle.  iverilog is not an AMS simulator, and the one thing it does not
know is the ``wreal`` net type; ``_for_iverilog`` rewrites those
declarations as ``wire real`` and changes nothing else.  The noise paths
(``EN_NOISE``, ``$rdist_normal``) are AMS-only and are not run here.
"""
from __future__ import annotations

import re
import shutil
import subprocess

import pytest

from pllsim import presets
from pllsim.export import export
from pllsim.guiutil import make_pll
from tests import field_dial as fd
from tests._require import require_tool
from tests.field_dial_spec import SPEC

IVERILOG = require_tool("iverilog")
VVP = require_tool("vvp")


def _code_sub(pattern: str, repl, text: str) -> str:
    """re.sub on the code of each line, leaving ``//`` comments alone (the
    block library's port comments say "wreal")."""
    out = []
    for line in text.split("\n"):
        code, sep, comment = line.partition("//")
        out.append(re.sub(pattern, repl, code) + sep + comment)
    return "\n".join(out)


def _wreal_names(text: str) -> list[str]:
    code = "\n".join(line.partition("//")[0] for line in text.split("\n"))
    return [n.strip() for decl in re.findall(r"\bwreal\s+([^;]+);", code)
            for n in decl.split(",")]


def _for_iverilog(text: str) -> str:
    """``wreal`` -> ``wire real``, folding a port's net type into its port
    declaration (iverilog takes a redeclared port as a duplicate)."""
    ports = {n for n in _wreal_names(text)
             if re.search(rf"\b(?:input|output)\s+{n}\b", text)}
    for n in ports:
        text = _code_sub(rf"\b(input|output)\s+{n}\b", rf"\1 wire real {n}", text)

    def decl(m: re.Match) -> str:
        keep = [n.strip() for n in m.group(1).split(",") if n.strip() not in ports]
        return f"wire real {', '.join(keep)};" if keep else ""
    return _code_sub(r"\bwreal\s+([^;]+);", decl, text)


def _compile(workdir, out: str, *sources: str) -> subprocess.CompletedProcess:
    return subprocess.run([IVERILOG, "-g2012", "-o", out, *sources],
                          cwd=workdir, capture_output=True, text=True, timeout=120)


def cosim(pll, tmp_path, name: str = "x", n: int = 1024) -> str:
    """Export ``pll``, run its own testbench on its own golden table, and
    return the verdict line the testbench prints (PASS ... / FAIL ...)."""
    export(pll, tmp_path, name=name, n_golden=n, n_vectors=64)
    rnm = tmp_path / name / "rnm"
    iv = rnm / "iv"
    iv.mkdir()
    for src, dst in ((f"{name}_top_rnm.vams", "top.sv"),
                     (f"tb_{name}_rnm.vams", "tb.sv")):
        (iv / dst).write_text(_for_iverilog((rnm / src).read_text()))
    shutil.copy(rnm / "golden_rnm.csv", iv)
    r = _compile(iv, "sim", "top.sv", "tb.sv")
    if r.returncode:
        return "does not compile: " + r.stderr.strip()[:400]
    out = subprocess.run([VVP, "sim"], cwd=iv, capture_output=True, text=True,
                         timeout=300).stdout
    lines = [ln for ln in out.splitlines() if ln.startswith(("PASS", "FAIL"))]
    return " | ".join(lines[:4]) if lines else "no verdict:\n" + out[-400:]


def _passed(verdict: str, n: int) -> bool:
    return verdict.startswith("PASS") and f"({n} cycles)" in verdict


# ------------------------------------------------------------ every preset

@pytest.mark.parametrize("preset", sorted(presets.ALL_PRESETS))
def test_the_exported_top_reproduces_its_golden_table(preset, tmp_path):
    v = cosim(presets.ALL_PRESETS[preset](), tmp_path)
    assert _passed(v, 1024), v


# --------------------------------------------- what the presets do not reach

VARIANTS = {
    # rounding: with the DCO dither off the word is rounded, and a bang-bang
    # filter with dyadic gains lands on exact halves
    "tdc-no-dither": ("adpll_100m_10p05g", {"dco_dither_order": "0"}),
    "bb-no-dither": ("adpll_bb_100m_10p05g", {"dco_dither_order": "0"}),
    "bb-iir-no-dither": ("adpll_bb_100m_10p05g", {"dlf.iir_lambdas": "(0.5,)",
                                               "dco_dither_order": "0"}),
    "tdc-gain-error": ("adpll_100m_10p05g", {"tdc.gain_error": "0.05"}),
    # IIR stages in both digital filters (PR C)
    "tdc-iir-none": ("adpll_100m_10p05g", {"dlf.iir_lambdas": "()"}),
    "tdc-iir-2": ("adpll_100m_10p05g", {"dlf.iir_lambdas": "(0.5, 0.25)"}),
    "bb-iir-2": ("adpll_bb_100m_10p05g", {"dlf.iir_lambdas": "(0.5, 0.25)"}),
    # every MASH order's text
    "bb-mash-1": ("adpll_bb_100m_10p05g", {"frac.mash_order": "1"}),
    "bb-mash-3": ("adpll_bb_100m_10p05g", {"frac.mash_order": "3"}),
    "cp-mash-1": ("cppll_frac_38p4m_6g", {"frac.mash_order": "1"}),
    "cp-mash-3": ("cppll_frac_38p4m_6g", {"frac.mash_order": "3"}),
    # DTC nonlinearity, sine and polynomial, on each top that has a DTC
    "cp-dtc-sin": ("cppll_frac_38p4m_6g", {"frac.dtc.inl_sin": "(1e-12, 1.0, 0.3)"}),
    "ss-dtc-sin": ("sspll_frac_19p2m_4p806g", {"frac.dtc.inl_sin": "(1e-12, 1.0, 0.3)"}),
    "sp-dtc-sin": ("spll_frac_52m_6p253g", {"frac.dtc.inl_sin": "(1e-12, 1.0, 0.3)"}),
    "bb-dtc-sin": ("adpll_bb_100m_10p05g", {"frac.dtc.inl_sin": "(2e-11, 1.0, 0.3)"}),
    "cp-dtc-poly": ("cppll_frac_38p4m_6g", {"frac.dtc.inl_poly": "(0.0, 2e-12, -2e-12)"}),
    "ss-dtc-poly": ("sspll_frac_19p2m_4p806g", {"frac.dtc.inl_poly": "(0.0, 2e-12, -2e-12)"}),
    "sp-dtc-poly": ("spll_frac_52m_6p253g", {"frac.dtc.inl_poly": "(0.0, 2e-12, -2e-12)"}),
    "bb-dtc-poly": ("adpll_bb_100m_10p05g", {"frac.dtc.inl_poly": "(0.0, 4e-11, -4e-11)"}),
    "cp-dtc-sin-poly": ("cppll_frac_38p4m_6g", {
        "frac.dtc.inl_sin": "(1e-12, 2.0, 0.3)",
        "frac.dtc.inl_poly": "(1e-13, 2e-12, -2e-12, 5e-13)"}),
    # the tuning law: coarse bands (odd and even counts), rails, nonlinearity
    "cp-bands-3": ("cppll_19p2m_4p8g", {"osc.n_bands": "3", "osc.band_step_hz": "2e8"}),
    "cp-bands-4": ("cppll_19p2m_4p8g", {"osc.n_bands": "4", "osc.band_step_hz": "2e8"}),
    "ss-bands-3": ("sspll_19p2m_4p8g", {"osc.n_bands": "3", "osc.band_step_hz": "2e8"}),
    "sp-bands-3": ("spll_100m_8g", {"osc.n_bands": "3", "osc.band_step_hz": "2e8"}),
    "cp-rail-low": ("cppll_frac_38p4m_6g", {"osc.v_min": "0.6362"}),
    "cp-rail-high": ("cppll_frac_38p4m_6g", {"osc.v_max": "0.6162"}),
    "ss-rails": ("sspll_frac_19p2m_4p806g", {"osc.v_min": "0.2", "osc.v_max": "0.8201"}),
    "sp-rail-low": ("spll_frac_52m_6p253g", {"osc.v_min": "0.8936"}),
    "cp-nonlinear": ("cppll_19p2m_4p8g", {"osc.nl1": "0.1", "osc.nl2": "-0.05"}),
    "cp-mismatch": ("cppll_19p2m_4p8g", {"cp.mismatch_pct": "5", "cp.leakage_a": "1e-9"}),
}


@pytest.mark.parametrize("case", sorted(VARIANTS))
def test_a_variant_top_reproduces_its_golden_table(case, tmp_path):
    preset, overrides = VARIANTS[case]
    v = cosim(make_pll(preset, overrides), tmp_path, n=4096)
    assert _passed(v, 4096), v


# ----------------------------------------------- every field, one notch on

#: rows that run per architecture (the rest are refused by the config or
#: structural); pinned so a row that silently stops running is seen
#: (the fields an architecture declares unused are no longer rows: 3, 1, 2
#: and 1 fewer since 2026-12; tests/test_dial_audit_forms.py holds the
#: export bit-identical with each of them set)
#: (one more each since ref_pn_slope, issue #97)
#: (one more on the two sampling loops since sampler.pulse_delay_s, issue
#: #108.  That row passes because neither the golden engine nor the top
#: carries the delay -- the export's report says so; it is not evidence
#: that the delay is exported)
#: (one more on the five loops that take osc.pn_table, issue #107.  That
#: row passes for the reason the oscillator's four Leeson rows always did:
#: the golden run is noiseless and the top is given no oscillator phase
#: noise at all.  With a table the export's report says so)
ROWS_RUN = {"CPPLL": 55, "SSPLL": 51, "SPLL": 53, "ADPLL:tdc": 29,
            "ADPLL:dtc_bbpd": 36, "ILCM": 25, "MDLL": 20}


@pytest.mark.parametrize("arch", sorted(SPEC))
def test_every_dialled_field_still_gives_a_top_that_matches(arch, tmp_path):
    """The dial audit's rows, reused: with any one configuration field a
    notch on, the top the export writes still reproduces the table the
    export writes.  A field the golden engine reads and the top does not
    carry shows up here (17 rows did: DTC INL, bands, rails)."""
    preset, rows = SPEC[arch]
    bad, n_run = [], 0
    for i, row in enumerate(rows):
        if row.skip or row.refused:
            continue
        value = row.step or fd.notch(preset, row.path, row.when)
        if value is None:
            continue
        pll = fd.build(preset, {**row.when, row.path: value})
        v = cosim(pll, tmp_path, name=f"r{i}", n=1024)
        shutil.rmtree(tmp_path / f"r{i}")
        n_run += 1
        if not _passed(v, 1024):
            bad.append(f"{row.path} -> {value}: {v[:200]}")
    assert n_run == ROWS_RUN[arch], f"{arch}: {n_run} rows ran"
    assert not bad, f"{arch}: {len(bad)} of {n_run} rows\n" + "\n".join(bad)


# ----------------------------------------------------- the harness itself

def test_a_wrong_top_fails_the_testbench(tmp_path):
    """The comparison has to be able to say FAIL: one IIR stage chained from
    the wrong signal, and the testbench reports the cycle."""
    pll = make_pll("adpll_bb_100m_10p05g", {"dlf.iir_lambdas": "(0.5, 0.25)"})
    export(pll, tmp_path, name="x", n_golden=1024, n_vectors=64)
    rnm = tmp_path / "x" / "rnm"
    top = (rnm / "x_top_rnm.vams").read_text()
    assert "LAM1*(iir0 - iir1)" in top
    (rnm / "bad.sv").write_text(_for_iverilog(
        top.replace("LAM1*(iir0 - iir1)", "LAM1*(x - iir1)")))
    (rnm / "tb.sv").write_text(_for_iverilog((rnm / "tb_x_rnm.vams").read_text()))
    assert _compile(rnm, "sim", "bad.sv", "tb.sv").returncode == 0
    out = subprocess.run([VVP, "sim"], cwd=rnm, capture_output=True, text=True,
                         timeout=300).stdout
    assert "FAIL x cycle" in out and "PASS" not in out, out[-300:]


def test_the_substitution_touches_only_the_net_type(tmp_path):
    """Take the net-type words out of both texts and they are the same
    text: nothing else of what is compiled differs from what is shipped."""
    export(presets.cppll_frac_38p4m_6g(), tmp_path, name="x", n_golden=64,
           n_vectors=64)
    rnm = tmp_path / "x" / "rnm"
    for f in ("x_top_rnm.vams", "tb_x_rnm.vams", "pllsim_vco_rnm.vams"):
        src = (rnm / f).read_text()
        got = _for_iverilog(src)
        assert _wreal_names(src) and not _wreal_names(got), f
        bare_src = _code_sub(r"\bwreal\s+[^;]+;", "", src)
        bare_got = _code_sub(r"\b(input|output) wire real\b", r"\1",
                             _code_sub(r"(?<!put )\bwire real\s+[^;]+;", "", got))
        assert bare_src.split() == bare_got.split(), f


@pytest.mark.parametrize("block", ["pllsim_lf_rnm", "pllsim_vco_rnm",
                                   "pllsim_dtc_rnm"])
def test_the_block_library_compiles(block, tmp_path):
    """The standalone blocks beside the top: no testbench ships for them, so
    this is elaboration only -- undeclared names, duplicate declarations."""
    export(presets.cppll_frac_38p4m_6g(), tmp_path, name="x", n_golden=64,
           n_vectors=64)
    rnm = tmp_path / "x" / "rnm"
    (rnm / "b.sv").write_text(_for_iverilog((rnm / f"{block}.vams").read_text()))
    r = _compile(rnm, "b", "b.sv")
    assert r.returncode == 0, r.stderr[:600]


def test_the_dtc_block_produces_the_delay_the_engine_does(tmp_path):
    """The standalone DTC block rounded twice as well (``x + 0.5`` assigned
    to an integer).  No testbench ships for it, so one is written here: for
    targets across the range, the delay from clk_in to clk_out is the one
    blocks.dtc.DTC.delay() returns, to the femtosecond the block's own
    timescale resolves -- a code off by one is 250 of them."""
    import numpy as np

    from pllsim.blocks.dtc import DTC, DTCConfig

    cfg = DTCConfig(t_res=250e-15, n_bits=10, inl_sin=(1e-12, 1.0, 0.3))
    dtc = DTC(cfg, np.random.default_rng(0), noise=False)
    # targets on a grid that is not the code grid, plus exact half codes
    targets = [(k * 0.37 - 180.0) * cfg.t_res for k in range(0, 1000, 7)]
    targets += [(k + 0.5 - 511.5) * cfg.t_res for k in (0, 1, 2, 3, 510, 511, 1021)]
    want_fs = [dtc.delay(t) * 1e15 for t in targets]

    export(presets.cppll_frac_38p4m_6g(), tmp_path, name="x", n_golden=64,
           n_vectors=64)
    rnm = tmp_path / "x" / "rnm"
    (rnm / "dtc.sv").write_text(_for_iverilog((rnm / "pllsim_dtc_rnm.vams").read_text()))
    stim = "\n".join(
        f"    t = {t!r}; #1000000 clk = 1; t0 = $realtime; @(posedge out);\n"
        f"    $display(\"D %0d %0.3f\", {i}, $realtime - t0); #400000 clk = 0;"
        for i, t in enumerate(targets))
    (rnm / "tbd.sv").write_text(f"""\
`timescale 1fs/1fs
module tbd;
  reg clk = 0;  real t, t0;  wire real tt, gc;  wire out;
  assign tt = t;  assign gc = 1.0;
  pllsim_dtc_rnm #(.T_RES({cfg.t_res!r}), .NBITS({cfg.n_bits}),
                   .INL_SIN_AMP({cfg.inl_sin[0]!r}), .INL_SIN_CYC({cfg.inl_sin[1]!r}),
                   .INL_SIN_PH({cfg.inl_sin[2]!r}))
    dut (.clk_in(clk), .t_target(tt), .gain_corr(gc), .clk_out(out));
  initial begin
{stim}
    $finish;
  end
endmodule
""")
    r = _compile(rnm, "simd", "dtc.sv", "tbd.sv")
    assert r.returncode == 0, r.stderr[:600]
    out = subprocess.run([VVP, "simd"], cwd=rnm, capture_output=True, text=True,
                         timeout=120).stdout
    got = {int(a): float(b) for a, b in re.findall(r"^D (\d+) ([\d.]+)$", out, re.M)}
    assert len(got) == len(targets), out[-300:]
    worst = max(abs(got[i] - want_fs[i]) for i in range(len(targets)))
    assert worst <= 1.0, (worst, [(i, got[i], want_fs[i]) for i in range(len(targets))
                                  if abs(got[i] - want_fs[i]) > 1.0][:5])
