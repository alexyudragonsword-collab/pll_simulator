"""One notch on every configuration field: the output it declares must move.

fmcw_radar did this to its own GUI spec (its tests/test_guispec.py) and
found, in days, a field no engine read, an option one engine silently
ignored and a parameter set that returned a wildly wrong number without an
error.  pllsim is upstream of four repositories that copy its files, so the
same defects travel.  This is the same audit here, and it only looks: no
library behaviour changes, and every finding is recorded, not fixed.

How it differs from tests/test_field_sensitivity.py, which already perturbs
every field:

* that gate accepts a change in *either* domain, anywhere.  Here a field
  declares *where* it reads (tests/field_dial_spec.py), and a domain it is
  declared not to act in must stay bit-identical -- so a noise source only
  simulate() knows, or a loop-filter pole only analyze() knows, is a row
  with a reason or a finding instead of a pass;
* a condition is checked from both sides: met, the reader moves; unmet, the
  same notch changes nothing, bit for bit;
* a refusal is a declared outcome, not a pass by default;
* NaN compares equal to NaN, which that gate's signature does not do
  (finding GATE: it has never examined the ILCM or the MDLL).

Runs on the seven reference presets of docs/config-reference.md (the
inventory), 282 fields.  Measured, 4 workers: 22 s with compiled kernels,
39 s interpreted (PLLSIM_JIT=0, which is how CI's sweep job runs it).
"""
from __future__ import annotations

import dataclasses
import inspect
import re
import sys
from pathlib import Path

import numpy as np
import pytest

from pllsim import presets
from pllsim.guiutil import config_from_dict, config_to_dict, enumerate_fields
from tests import field_dial as fd
from tests.field_dial_spec import (
    CORNER_AXES,
    CORNER_NOTCH,
    FINDING_IDS,
    FINDINGS,
    NOT_IN_FORMS,
    OPTION_NOTCH,
    OPTION_OBJECTS,
    OPTIONS_IGNORED_ON_INTEGER_N,
    RUN_OPTIONS,
    SPEC,
    VENDORED_BY,
    WHY,
    rows,
    summary,
)

pytestmark = pytest.mark.sensitivity

ROOT = Path(__file__).resolve().parents[1]
ROWS = list(rows())
ARCHS = list(SPEC)


def _fail(problems: list[str]) -> None:
    assert not problems, f"{len(problems)} row(s):\n  " + "\n  ".join(problems)


# ------------------------------------------------------------ the main audit
# One test per architecture, not per field: 282 parametrized cases would put
# the suite's collected count outside the band README.md and the report deck
# state it in (tests/test_docs_consistency.py), and this audit changes no
# shipped number.  Every failing row of the architecture is listed at once.
def _one_notch(arch, preset, d) -> str | None:
    """Condition met: every declared reader moves, and a domain declared
    silent stays bit-identical.  Returns what is wrong, or None."""
    what = f"{arch} {d.path}"
    if d.skip:
        return None if fd.notch(preset, d.path) is None else f"{what}: a notch exists"
    value = d.step or fd.notch(preset, d.path, d.when)
    if value is None:
        return f"{what}: no notch, and not declared skip"
    what += f" -> {value}"
    if d.refused:
        try:
            fd.dialled(preset, d.path, value)
        except ValueError as e:
            return None if d.refused in str(e) else f"{what}: refused, but with {e}"
        return f"{what}: declared refused, and was accepted"
    a0, s0 = fd.baseline(preset, d.when, d.ctx)
    a1, s1 = fd.dialled(preset, d.path, value, d.when, d.ctx)
    for dom, reader, m, x in (("analyze()", d.A, fd.moved(a0, a1), fd.changed_at_all(a0, a1)),
                              ("simulate()", d.S, fd.moved(s0, s1), fd.changed_at_all(s0, s1))):
        if reader and reader not in m:
            return f"{what}: {dom} reader {reader!r} did not move (moved: {m})"
        if not reader and x:
            return f"{what}: declared silent in {dom}, but {x} changed -- {_silent_hint(d)}"
    return None


def _silent_hint(d) -> str:
    if d.finding:
        return (f"finding {d.finding} no longer reproduces: declare the reader, drop "
                "the finding if this was its last row, and regenerate docs/roadmap.md")
    return "declare the reader"


@pytest.mark.parametrize("arch", ARCHS)
def test_one_notch(arch):
    preset, ds = SPEC[arch]
    _fail([m for m in (_one_notch(arch, preset, d) for d in ds) if m])


def _other_side(arch, preset, d) -> str | None:
    """The same notch with the condition not met: bit-identical, or refused.

    ``when`` (configuration): the stock preset, in both domains, with and
    without the run options the reader needs.  ``ctx`` (run options): the
    conditioned configuration under the default run, simulate() only.
    """
    what = f"{arch} {d.path}"
    if d.when:
        value = fd.notch(preset, d.path)
        if d.unmet == "refused":
            try:
                fd.dialled(preset, d.path, value)
                return f"{what} -> {value}: accepted without {d.when}"
            except ValueError:
                pass
        else:
            for ctx in ({}, d.ctx) if d.ctx else ({},):
                a0, s0 = fd.baseline(preset, None, ctx)
                a1, s1 = fd.dialled(preset, d.path, value, None, ctx)
                x = fd.changed_at_all(a0, a1) + fd.changed_at_all(s0, s1)
                if x:
                    return f"{what} -> {value} without {d.when}: {x} changed"
    if d.ctx:
        value = d.step or fd.notch(preset, d.path, d.when)
        _a0, s0 = fd.baseline(preset, d.when, None)
        _a1, s1 = fd.dialled(preset, d.path, value, d.when, None)
        if fd.changed_at_all(s0, s1):
            return f"{what} -> {value}: moves {fd.changed_at_all(s0, s1)} without {d.ctx}"
    return None


@pytest.mark.parametrize("arch", ARCHS)
def test_condition_unmet_changes_nothing(arch):
    preset, ds = SPEC[arch]
    cond = [d for d in ds if d.when or d.ctx]
    assert cond, f"{arch}: no conditional row -- then this test checks nothing"
    _fail([m for m in (_other_side(arch, preset, d) for d in cond) if m])


# ----------------------------------------------------------- the inventories
def _reference_doc_fields() -> dict[str, list[str]]:
    """section preset -> field paths, parsed from docs/config-reference.md."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in (ROOT / "docs" / "config-reference.md").read_text().splitlines():
        m = re.search(r"`presets\.(\w+)\(\)`", line)
        if m:
            cur = m.group(1)
            out[cur] = []
        m = re.match(r"\| `([\w.]+)` \|", line)
        if m and cur:
            out[cur].append(m.group(1))
    return out


def test_declarations_are_the_reference_page_and_the_forms():
    """Three inventories, one list: the generated reference page, the form
    fields of its seven presets, and the rows declared here."""
    doc = _reference_doc_fields()
    assert sorted(doc) == sorted(p for p, _ds in SPEC.values())
    for arch, (preset, ds) in SPEC.items():
        declared = [d.path for d in ds]
        forms = [s.path for s in enumerate_fields(fd.build(preset).cfg)]
        assert declared == forms, f"{arch}: declarations differ from the forms"
        # the page groups by sub-config, so only the set is comparable
        assert sorted(doc[preset]) == sorted(forms), f"{arch}: config-reference.md is stale"
        assert len(doc[preset]) == len(set(doc[preset]))
        assert fd.label(fd.build(preset)) == arch


def test_every_preset_field_is_declared():
    """All 18 presets, not only the seven dialled: a field that exists on a
    benchmark preset has a row under its architecture."""
    for name in presets.ALL_PRESETS:
        pll = fd.build(name)
        declared = {d.path for d in SPEC[fd.label(pll)][1]}
        missing = [s.path for s in enumerate_fields(pll.cfg) if s.path not in declared]
        assert not missing, f"{name}: no declaration for {missing}"


def _raw_fields(cfg, prefix=""):
    for f in dataclasses.fields(cfg):
        v = getattr(cfg, f.name)
        yield prefix + f.name, v
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            yield from _raw_fields(v, f"{prefix}{f.name}.")


def test_fields_no_form_can_reach():
    """Config-tree fields that are neither a form field nor a populated
    sub-config (finding INV for the two that are real knobs)."""
    seen = set()
    for name in presets.ALL_PRESETS:
        cfg = fd.build(name).cfg
        forms = {s.path for s in enumerate_fields(cfg)}
        for path, v in _raw_fields(cfg):
            container = dataclasses.is_dataclass(v) or hasattr(v, "step")
            if path not in forms and not container and not any(
                    p.startswith(path + ".") for p in forms):
                seen.add(path)
    assert seen == set(NOT_IN_FORMS), (
        f"unreachable fields changed: new {sorted(seen - set(NOT_IN_FORMS))}, "
        f"gone {sorted(set(NOT_IN_FORMS) - seen)}")
    # the reference generator names a lock_detect group that never renders
    gen = (ROOT / "docs" / "gen_config_reference.py").read_text()
    assert '"lock_detect"' in gen
    assert "lock_detect" not in (ROOT / "docs" / "config-reference.md").read_text()


def test_the_lock_detector_no_form_can_reach_does_work():
    """INV, the other half: all three LockDetectConfig fields are readable
    once set in code (CPPLL, 5 MHz start offset, 10 ps window)."""
    from pllsim.blocks.lockdetect import LockDetectConfig

    def run(ld):
        p = fd.build("cppll_19p2m_4p8g")
        p.cfg.lock_detect = ld
        s = p.simulate(20_000, seed=1, f_start_offset=5e6)
        return s.extra["lock_detect_time_s"], s.extra["lock_detect"].lock_fraction

    base = LockDetectConfig(window_s=1e-11)
    ref = run(base)
    for name, value in (("window_s", 1.1e-11), ("count", 65), ("down_weight", 5)):
        assert run(dataclasses.replace(base, **{name: value})) != ref, name


def test_preset_names_match_their_configs():
    """A preset's name states fref and fout.  Two do not (finding INV): the
    'adpll_..._100m_10g' pair is 10.0503 GHz, FCW 100.503."""
    off = {}
    for name, factory in presets.ALL_PRESETS.items():
        c = factory().cfg
        toks = re.findall(r"(\d+(?:p\d+)?)([mg])(?:_|$)", name)
        vals = [float(a.replace("p", ".")) * (1e6 if u == "m" else 1e9) for a, u in toks]
        assert len(vals) == 2, name
        if abs(vals[0] - c.fref) / c.fref > 2e-3 or abs(vals[1] - c.fout) / c.fout > 2e-3:
            off[name] = c.fout
    assert off == {"adpll_100m_10g": 10.0503e9, "adpll_bb_100m_10g": 10.0503e9}


def test_config_file_keys():
    """Keys a config file carries, and which of them loading checks."""
    d = config_to_dict(fd.build("cppll_19p2m_4p8g"), "cppll_19p2m_4p8g")
    assert sorted(d) == ["arch", "fields", "format", "pllsim", "preset"]
    for key, bad in (("format", "x"), ("preset", "no_such_preset")):
        with pytest.raises(ValueError):
            config_from_dict({**d, key: bad})
    with pytest.raises(ValueError):
        config_from_dict({**d, "fields": {**d["fields"], "no.such.field": 1.0}})
    # finding INV: 'arch' and 'pllsim' are written and never checked
    pll, _name = config_from_dict({**d, "arch": "ADPLL", "pllsim": "9.9.9"})
    assert type(pll).__name__ == "CPPLL"


def test_an_empty_form_edit_moves_a_fractional_preset():
    """Finding INV, item 4: apply_overrides re-derives frac.frac from the
    frequency plan, and that is not the literal the preset was written with.
    The audit builds every baseline through the same path for this reason."""
    from pllsim.guiutil import apply_overrides
    stock = presets.ALL_PRESETS["cppll_frac_38p4m_6g"]()
    edited = presets.ALL_PRESETS["cppll_frac_38p4m_6g"]()
    apply_overrides(edited.cfg, {})
    assert stock.cfg.frac.frac != edited.cfg.frac.frac
    assert abs(stock.cfg.frac.frac - edited.cfg.frac.frac) < 1e-12
    a, b = stock.analyze().spurs_analytic, edited.analyze().spurs_analytic
    assert a["frac_offset_hz"] == 9696000.0 and b["frac_offset_hz"] != 9696000.0
    # integer-N presets have no fraction to re-derive
    s2, e2 = (presets.ALL_PRESETS["cppll_19p2m_4p8g"]() for _ in range(2))
    apply_overrides(e2.cfg, {})
    assert not fd.changed_at_all(fd.analyze_parts(s2.analyze()), fd.analyze_parts(e2.analyze()))


# --------------------------------------------------------------- run options
def _option_value(opt, n):
    v = OPTION_NOTCH[opt]
    if isinstance(v, str):
        kind, x = v.split(":")
        return np.full(n, float(x)) if kind == "const" else np.linspace(0.0, float(x), n)
    return v


def _run_record(preset, when, options):
    """The per-cycle record and calibration traces, exactly.  fine_oversample
    is read in what postprocess derives instead: on the ILCM and MDLL the
    reference-rate record is the same at any oversampling."""
    pll = fd.build(preset, when)
    n = fd.n_cycles(pll)
    kw = {"seed": fd.SEED}
    kw.update({k: _option_value(k, n) for k in options})
    parts = fd.simulate_parts(pll.simulate(n, **kw))
    readers = ("run", "cal", "post") if "fine_oversample" in options else ("run", "cal")
    return tuple(parts[r][1] for r in readers)


def test_every_run_option_is_declared():
    """Each engine's simulate() signature is the inventory of its options."""
    for arch, (preset, _ds) in SPEC.items():
        params = set(inspect.signature(type(fd.build(preset)).simulate).parameters)
        params -= {"self", "n_cycles"} | OPTION_OBJECTS
        assert params == set(RUN_OPTIONS[arch]), arch


def _run_option(arch, opt) -> str | None:
    preset = SPEC[arch][0]
    decl = RUN_OPTIONS[arch][opt]
    what = f"{arch} simulate({opt}=...)"
    if decl[0] == "refused":
        try:
            _run_record(preset, None, [opt])
        except (TypeError, ValueError) as e:
            return None if decl[1] in str(e) else f"{what}: refused, but with {e}"
        return f"{what}: declared refused, and was accepted"
    if decl[0] == "same":
        if _run_record(preset, None, [opt]) != _run_record(preset, None, []):
            return f"{what}: now changes the run -- declare it (it was {decl[1]!r})"
        return None
    when, ctx = (decl[1], decl[2]) if len(decl) == 3 else ({}, {})
    others = list(ctx)
    if _run_record(preset, when, [opt] + others) == _run_record(preset, when, others):
        return f"{what}: did not change the run"
    if when and _run_record(preset, None, [opt]) != _run_record(preset, None, []):
        return f"{what}: changes the run without {when}"
    if ctx and _run_record(preset, when, [opt]) != _run_record(preset, when, []):
        return f"{what}: changes the run without {others}"
    return None


@pytest.mark.parametrize("arch", ARCHS)
def test_run_option(arch):
    """Every simulate() option of the engine: moves the run where declared
    (and not without its condition), is refused, or -- declared 'same' --
    leaves the run bit-identical."""
    for decl in RUN_OPTIONS[arch].values():
        if decl[0] == "same":
            assert decl[1] in FINDING_IDS or len(decl[1]) > 10
    _fail([m for m in (_run_option(arch, o) for o in RUN_OPTIONS[arch]) if m])


def test_dtc_options_are_ignored_on_integer_n():
    """Finding OPTS: no DTC, and the DTC options are accepted and dropped.
    The TDC-mode ADPLL refuses the same two (test_run_option)."""
    for preset, opts in OPTIONS_IGNORED_ON_INTEGER_N.items():
        for opt in opts:
            assert _run_record(preset, None, [opt]) == _run_record(preset, None, []), (
                f"{preset}: {opt} now acts or is refused -- revisit finding OPTS")


# ------------------------------------------------------------------- corners
def _corner_row(preset, **axis):
    from pllsim.corners import Corner, corner_report
    r = corner_report(fd.build(preset), [Corner("x", **axis)])[0]
    return (fd._ns(r.jitter_fs), fd._ns(r.f_ugb_hz), fd._ns(r.pm_deg),
            fd._ns(r.peaking_db), tuple(r.notes), r.error)


def test_every_corner_axis_is_declared():
    from pllsim.corners import Corner
    axes = {f.name for f in dataclasses.fields(Corner)} - {"name"}
    assert axes == set(CORNER_AXES) == set(CORNER_NOTCH)
    for axis, (moving, rest) in CORNER_AXES.items():
        assert moving | set(rest) == set(SPEC) and not moving & set(rest), axis
        for why in rest.values():
            assert why in FINDING_IDS or why in WHY or why == "n/a", (axis, why)


def test_corner_axis():
    """Each corner axis on each architecture's report row: it moves where it
    is declared to, and is identical where it is declared not to (findings
    VDD, TEMP, CORNERF0 and INERT are the 'not' rows that should)."""
    problems = []
    for arch, (preset, _ds) in SPEC.items():
        ref = _corner_row(preset)
        for axis, (moving, rest) in CORNER_AXES.items():
            changed = _corner_row(preset, **{axis: CORNER_NOTCH[axis]}) != ref
            if arch in moving and not changed:
                problems.append(f"Corner.{axis} no longer moves the {arch} report row")
            if arch not in moving and changed:
                problems.append(f"Corner.{axis} now moves the {arch} report row: declare "
                                f"it (it was {rest[arch]!r})")
    _fail(problems)


def test_vdd_axis_needs_pushing_and_a_nonlinear_law():
    """Finding VDD, with its condition spelt out: no preset sets pushing;
    with pushing alone the row is still identical; with a nonlinear tuning
    law as well it finally moves."""
    assert not [n for n, f in presets.ALL_PRESETS.items() if f().cfg.osc.pushing_hz_v]
    from pllsim.corners import Corner, corner_report

    def jit(ov, vdd):
        return corner_report(fd.build("cppll_19p2m_4p8g", ov), [Corner("x", vdd=vdd)])[0].jitter_fs

    push = {"osc.pushing_hz_v": "1e7"}
    assert jit(push, 0.9) == jit(push, 1.0)
    both = {**push, "osc.nl1": "0.2"}
    assert jit(both, 0.9) != jit(both, 1.0)


def test_selector_requirement_fields():
    """pllsim.selector.Requirement: each field moves the report."""
    from pllsim.selector import Requirement, select
    base = Requirement(fref=100e6, fout=10e9, jitter_fs_max=100.0)

    def sig(req):
        rep = select(req)
        best = rep.best
        return (tuple((c.arch, fd._ns(c.jitter_fs), c.feasible, tuple(c.notes))
                      for c in rep.candidates), rep.table(), getattr(best, "arch", None))

    ref = sig(base)
    notches = dict(fref=110e6, fout=10.1e9, jitter_fs_max=60.0, int_band=(1e4, 5e7),
                   modulation=True, ring_ok=False)
    assert set(notches) == {f.name for f in dataclasses.fields(Requirement)}
    for name, value in notches.items():
        assert sig(dataclasses.replace(base, **{name: value})) != ref, name


# ------------------------------------------- findings that are not one field
def test_free_error_past_the_lock_range_is_not_flagged():
    """Finding FREERR: five times past the stated lock range, analyze()
    returns a spur above the carrier and the same notes as at zero error."""
    pll = fd.build("ilcm_250m_12g")
    ok, far = pll.analyze(), pll.analyze(f_free_error=3.6e8)
    assert any("lock range" in n and "75.0 MHz" in n for n in ok.notes)
    assert far.spurs_analytic["inj_spur_ref_offset"] > 0.0          # +3.2 dBc
    assert far.notes == ok.notes and far.jitter_fs == ok.jitter_fs
    m = fd.build("mdll_150m_2p4g")
    assert m.analyze(f_free_error=3.6e8).spurs_analytic["ref_spur"] > 0.0   # +7.6 dBc
    assert m.analyze(f_free_error=3.6e8).notes == m.analyze().notes


def test_noise_free_exact_settle_crashes_postprocess():
    """Finding DIV0.  When this stops raising, drop the finding."""
    pll = fd.build("sspll_19p2m_4p8g", {"fref": "9.6M"})
    with pytest.raises(ZeroDivisionError):
        pll.simulate(4000, seed=1, noise=False)
    pll.simulate(4000, seed=1)                  # the noisy run is fine


def test_the_older_gate_cannot_fail_on_ilcm_and_mdll():
    """Finding GATE: its analyze() signature is unequal to itself wherever
    the phase margin is NaN, so every field of those presets 'moves'."""
    import tests.test_field_sensitivity as gate
    blind = []
    for name in sorted(presets.ALL_PRESETS):
        a = gate._sig_analyze(fd.build(name).analyze())
        b = gate._sig_analyze(fd.build(name).analyze())
        if a != b:
            blind.append(name)
    assert blind == ["bench_elshazly13_mdll_375m_1p5g", "bench_helal09_ilcm_50m_3p2g",
                     "ilcm_250m_12g", "mdll_150m_2p4g"]
    # the readers here do not have the hole
    for name in blind:
        a, b = (fd.analyze_parts(fd.build(name).analyze()) for _ in range(2))
        assert not fd.changed_at_all(a, b)


# ----------------------------------------------------- the register itself
def test_the_register_is_consistent():
    """Every code used in a row is defined, every finding is held by a row
    or a named test, and vendoring is stated for files that exist."""
    used = set()
    for arch, _preset, d in ROWS:
        assert sum(map(bool, (d.skip, d.refused))) <= 1
        if d.skip or d.refused:
            continue
        silent = d.A is None or d.S is None
        assert silent == bool(d.why or d.finding), (
            f"{arch} {d.path}: a silent domain needs a why or a finding, and only then")
        assert not (d.why and d.finding), f"{arch} {d.path}"
        if d.why:
            assert d.why in WHY, d.why
        if d.finding:
            assert d.finding in FINDING_IDS, d.finding
            used.add(d.finding)
        assert d.A in (None, *fd.A_READERS) and d.S in (None, *fd.S_READERS)
    for _axis, (_moving, rest) in CORNER_AXES.items():
        used |= set(rest.values()) & FINDING_IDS
    for opts in RUN_OPTIONS.values():
        used |= {v[1] for v in opts.values() if v[0] == "same"} & FINDING_IDS
    used |= set(NOT_IN_FORMS.values()) & FINDING_IDS
    here = Path(__file__).read_text()
    for f in FINDINGS:
        names = re.findall(r"test_\w+", f.pinned_by)
        assert f.id in used or names, f"finding {f.id} is held by nothing"
        for n in names:
            assert f"def {n}(" in here, f"{f.id}: no test named {n}"
        for path in f.files:
            assert (ROOT / path).exists(), path
    for path in VENDORED_BY:
        assert (ROOT / path).exists(), path
    assert len(FINDING_IDS) == len(FINDINGS)


def test_summary_counts():
    """The numbers the roadmap and the PR quote."""
    s = summary()
    assert s == {"fields": 282, "passes": 165, "conditional": 39, "single-domain": 36,
                 "refused": 18, "finding": 22, "skipped": 2}
    assert s["fields"] == sum(v for k, v in s.items() if k != "fields")
    assert len(FINDINGS) == 15


if __name__ == "__main__":      # python -m tests.test_field_dial
    print(summary(), file=sys.stderr)
