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
* NaN compares equal to NaN.  That gate's signature did not, until this
  audit: a NaN phase margin made every ILCM and MDLL field count as moved,
  so two of six architectures had never been examined.

Runs on the seven reference presets of docs/config-reference.md (the
inventory): 272 form fields, and the 11 their architectures declare unused
and no form shows.  Measured, 4 workers: 22 s with compiled kernels,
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
from pllsim.guiutil import (
    apply_overrides,
    config_from_dict,
    config_to_dict,
    enumerate_fields,
    off_form_fields,
    unused_fields,
)
from tests import field_dial as fd
from tests.field_dial_spec import (
    CORNER_AXES,
    CORNER_NOTCH,
    CORNER_WHEN,
    FINDING_IDS,
    FINDINGS,
    NOT_IN_FORMS,
    OPTION_NOTCH,
    OPTION_OBJECTS,
    OPTIONS_REFUSED_ON_INTEGER_N,
    REFUSAL_CLAIMS,
    RUN_OPTIONS,
    SPEC,
    UNUSED,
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
# One test per architecture, not per field: 272 parametrized cases would put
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
        if line.startswith("### Not on the form"):
            cur = None                      # that table is _off_form_doc's
        m = re.match(r"\| `([\w.]+)` \|", line)
        if m and cur:
            out[cur].append(m.group(1))
    return out


def _off_form_doc() -> dict[str, dict[str, str]]:
    """section preset -> {path: why}, from the page's "Not on the form"."""
    out: dict[str, dict[str, str]] = {}
    cur, inside = None, False
    for line in (ROOT / "docs" / "config-reference.md").read_text().splitlines():
        m = re.search(r"`presets\.(\w+)\(\)`", line)
        if m:
            cur, inside = m.group(1), False
            out[cur] = {}
        elif line.startswith("### "):
            inside = line.startswith("### Not on the form")
        m = re.match(r"\| `([\w.]+)` \| (.+) \|$", line)
        if m and cur and inside:
            out[cur][m.group(1)] = m.group(2)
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
    """Every config-tree field that is neither a form field nor a populated
    sub-config is accounted for: declared unused by its architecture, or one
    of the five in NOT_IN_FORMS.  guiutil.off_form_fields gives each a
    reason (it raises on one without), and the reference page prints them.

    Until 2026-12 this was finding INV: lock_detect and frac.dtc_lut_cal
    were documented nowhere, and the page's generator carried a lock_detect
    heading that could not render."""
    seen = set()
    for name in presets.ALL_PRESETS:
        cfg = fd.build(name).cfg
        forms = {s.path for s in enumerate_fields(cfg)}
        mine = set()
        for path, v in _raw_fields(cfg):
            container = dataclasses.is_dataclass(v) or hasattr(v, "step")
            if path not in forms and not container and not any(
                    p.startswith(path + ".") for p in forms):
                mine.add(path)
        off = off_form_fields(cfg)
        assert mine == set(off), f"{name}: {sorted(mine ^ set(off))}"
        assert all(len(why) > 20 for why in off.values()), name
        unused = set(UNUSED[fd.label(fd.build(name))])
        assert unused <= mine, f"{name}: {sorted(unused - mine)}"
        seen |= mine - unused
    assert seen == set(NOT_IN_FORMS), (
        f"unreachable fields changed: new {sorted(seen - set(NOT_IN_FORMS))}, "
        f"gone {sorted(set(NOT_IN_FORMS) - seen)}")
    # the page says it, per architecture, in the words the code holds
    doc = _off_form_doc()
    for _arch, (preset, _ds) in SPEC.items():
        assert doc[preset] == off_form_fields(fd.build(preset).cfg), preset
    assert "lock_detect" in doc["cppll_frac_38p4m_6g"]
    gen = (ROOT / "docs" / "gen_config_reference.py").read_text()
    assert '"lock_detect":' not in gen         # the heading that never rendered


def test_a_field_with_no_reason_cannot_hide():
    """off_form_fields refuses a config field that no form shows and that
    nothing explains -- which is how lock_detect sat undocumented."""
    from pllsim import guiutil
    cfg = fd.build("cppll_19p2m_4p8g").cfg
    saved = guiutil._OFF_FORM.pop("lock_detect")
    try:
        with pytest.raises(KeyError, match="lock_detect is in no form"):
            off_form_fields(cfg)
    finally:
        guiutil._OFF_FORM["lock_detect"] = saved
    assert "lock_detect" in off_form_fields(cfg)


@pytest.mark.parametrize("arch", ARCHS)
def test_unused_fields_are_read_by_nothing(arch):
    """What an architecture declares unused, dialled past the form the way
    an old config file sets it: both domains bit-identical, or the config's
    own refusal.  And the declaration is the code's, not this file's."""
    preset, ds = SPEC[arch]
    want = UNUSED[arch]
    cfg = fd.build(preset).cfg
    assert set(unused_fields(cfg)) == set(want), arch
    assert not set(want) & {d.path for d in ds}
    full = {s.path: s for s in enumerate_fields(cfg, unused=True)}
    assert set(want) <= set(full) and not set(want) & {
        s.path for s in enumerate_fields(cfg)}
    problems = []
    for path, refusal in want.items():
        value = fd.step(full[path], fd.build(preset))
        assert value is not None, path

        def dial(path=path, value=value):
            pll = fd.build(preset)
            apply_overrides(pll.cfg, {path: value}, from_file=True)
            return pll
        if refusal:
            with pytest.raises(ValueError, match=re.escape(refusal)):
                dial()
            continue
        a0, s0 = fd.baseline(preset)
        a1 = fd.analyze_parts(dial().analyze())
        s1 = fd.simulate_parts(fd.run_simulate(dial()))
        x = fd.changed_at_all(a0, a1) + fd.changed_at_all(s0, s1)
        if x:
            problems.append(f"{arch} {path} -> {value}: declared unused, but "
                            f"{x} changed -- give it a row and drop it from "
                            "the config's unused_fields()")
        # and typed by hand it is refused, with the config's reason
        with pytest.raises(ValueError, match=re.escape(f"{path} is not used by")):
            fd.build(preset, {path: value})
    _fail(problems)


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
    # down_weight is dialled DOWN: the pull-in crosses the window once and
    # does not bounce back out, so a heavier penalty has nothing to penalise
    # (4 -> 5 and 4 -> 20 read the same); 4 -> 1 locks 0.4 us earlier
    for name, value in (("window_s", 1.1e-11), ("count", 65), ("down_weight", 1)):
        assert run(dataclasses.replace(base, **{name: value})) != ref, name


def test_preset_names_match_their_configs():
    """A preset's name states fref and fout, and its config has them (to
    0.2 %).  Until 2026-12 two did not (finding INV): the ADPLL pair was
    '..._100m_10g' at 10.0503 GHz, FCW 100.503.  They are '..._100m_10p05g'
    now, and the old names are aliases -- which, being the names that were
    wrong, are the two this check must still find wrong."""
    def off(name, cfg):
        toks = re.findall(r"(\d+(?:p\d+)?)([mg])(?:_|$)", name)
        vals = [float(a.replace("p", ".")) * (1e6 if u == "m" else 1e9) for a, u in toks]
        assert len(vals) == 2, name
        return (abs(vals[0] - cfg.fref) / cfg.fref > 2e-3
                or abs(vals[1] - cfg.fout) / cfg.fout > 2e-3)

    assert not [n for n, f in presets.ALL_PRESETS.items() if off(n, f().cfg)]
    assert sorted(n for n in presets.PRESET_ALIASES
                  if off(n, presets.ALL_PRESETS[n]().cfg)) == [
        "adpll_100m_10g", "adpll_bb_100m_10g"]


def test_config_file_keys():
    """Keys a config file carries, and which of them loading checks: all but
    'pllsim', the writer's version, which is provenance (older files load)."""
    d = config_to_dict(fd.build("cppll_19p2m_4p8g"), "cppll_19p2m_4p8g")
    assert sorted(d) == ["arch", "fields", "format", "pllsim", "preset"]
    for key, bad in (("format", "x"), ("preset", "no_such_preset"), ("arch", "ADPLL")):
        with pytest.raises(ValueError):
            config_from_dict({**d, key: bad})
    with pytest.raises(ValueError):
        config_from_dict({**d, "fields": {**d["fields"], "no.such.field": 1.0}})
    pll, _name = config_from_dict({**d, "pllsim": "9.9.9"})
    assert type(pll).__name__ == "CPPLL"
    no_arch = {k: v for k, v in d.items() if k != "arch"}       # a file without it
    assert type(config_from_dict(no_arch)[0]).__name__ == "CPPLL"


def test_an_empty_form_edit_leaves_a_fractional_preset_alone():
    """apply_overrides re-derives frac.frac only when the frequency plan
    moved.  It used to re-derive on every edit, and (fout/fref) % 1 is not
    the literal the preset was written with: frac_offset_hz went 9696000.0
    -> 9695999.999999912 on an edit to an unrelated field."""
    from pllsim.guiutil import apply_overrides
    for name in ("cppll_frac_38p4m_6g", "sspll_frac_19p2m_4p806g",
                 "spll_frac_52m_6p253g", "adpll_bb_100m_10p05g"):
        stock, edited = (presets.ALL_PRESETS[name]() for _ in range(2))
        apply_overrides(edited.cfg, {})
        assert stock.cfg.frac.frac == edited.cfg.frac.frac, name
        assert not fd.changed_at_all(fd.analyze_parts(stock.analyze()),
                                     fd.analyze_parts(edited.analyze())), name
    # a moved plan is still followed
    p = presets.ALL_PRESETS["cppll_frac_38p4m_6g"]()
    apply_overrides(p.cfg, {"fout": repr(p.cfg.fout + 1e6)})
    assert p.cfg.frac.frac == pytest.approx((p.cfg.fout / p.cfg.fref) % 1.0, abs=1e-12)
    assert p.cfg.frac.frac != presets.ALL_PRESETS["cppll_frac_38p4m_6g"]().cfg.frac.frac


# ----------------------------------------------------------------- refusals
def _past_validation(preset, assigns):
    """The preset with ``assigns`` set after construction: what the engine
    would do if the refusal were not there."""
    pll = presets.ALL_PRESETS[preset]()
    for path, value in assigns.items():
        *head, leaf = path.split(".")
        obj = pll.cfg
        for h in head:
            obj = getattr(obj, h)
        object.__setattr__(obj, leaf, value)
    return pll


def _both(pll, **run):
    return (fd.analyze_parts(pll.analyze()),
            fd.simulate_parts(pll.simulate(20_000, **fd.simulate_kwargs(pll, seed=fd.SEED),
                                           **run)))


# A field can be inert in a quiet run and act under a stimulus: the ILCM's
# pushing_hz_v did nothing without a supply ripple, so a default run alone
# would have confirmed its false "no effect".  No-effect claims are checked
# in both.
_STIMULI = ({}, {"supply_ripple": (0.05, 1e6)})


def test_every_refusal_is_a_checked_claim():
    """Each refused row has a claim, and each claim holds past validation:
    a "no-effect" refusal must really have none (ILCM pushing_hz_v said it
    had none and had one), and an "acts" refusal must really change the run.
    Every claim must also still be refused through the ordinary path.

    Claims use values that act without diverging: a NaN raises in the
    interpreted kernels (CI's sweep job) where the compiled ones carry it."""
    refused = {(a, d.path) for a, _p, d in ROWS if d.refused}
    claimed = {(a, k) for a, cs in REFUSAL_CLAIMS.items() for assigns, _c in cs
               for k in assigns}
    assert refused <= claimed, f"refusals with no checked claim: {sorted(refused - claimed)}"
    problems = []
    for arch, claims in REFUSAL_CLAIMS.items():
        preset = SPEC[arch][0]
        for assigns, claim in claims:
            with pytest.raises(ValueError):
                fd.build(preset, {k: repr(v) for k, v in assigns.items()})
            if claim == "nowhere":
                msg = next(d.refused for a_, _p, d in ROWS
                           if a_ == arch and d.path in assigns and d.refused)
                pll = _past_validation(preset, assigns)
                for name, call in (("analyze()", pll.analyze),
                                   ("simulate()", lambda p=pll: p.simulate(2000))):
                    try:
                        call()
                    except ValueError as e:
                        if msg not in str(e):
                            problems.append(f"{arch} {sorted(assigns)}: past the "
                                            f"constructor {name} refuses with {e}")
                    else:
                        problems.append(f"{arch} {sorted(assigns)}: refused at "
                                        f"construction, and {name} runs on it")
                continue
            for run in (_STIMULI if claim == "no-effect" else _STIMULI[:1]):
                base = _both(fd.build(preset), **run)
                a, s = _both(_past_validation(preset, assigns), **run)
                changed = fd.changed_at_all(base[0], a) + fd.changed_at_all(base[1], s)
                if claim == "no-effect" and changed:
                    problems.append(f"{arch} {assigns} {run or ''}: refused as having no "
                                    f"effect, but {changed} change past the refusal")
                if claim == "acts" and not fd.changed_at_all(base[1], s):
                    problems.append(f"{arch} {assigns}: refused as computing something "
                                    "wrong, but the run does not change past the refusal")
    _fail(problems)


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
    when, ctx = (decl[1], decl[2]) if len(decl) >= 3 else ({}, {})
    others = list(ctx)
    if _run_record(preset, when, [opt] + others) == _run_record(preset, when, others):
        return f"{what}: did not change the run"
    if when and _run_record(preset, None, [opt]) != _run_record(preset, None, []):
        return f"{what}: changes the run without {when}"
    if ctx and len(decl) == 4:        # without its companion option: refused
        try:
            _run_record(preset, when, [opt])
        except TypeError:
            return None
        return f"{what}: accepted without {others}"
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


def test_dtc_options_are_refused_on_integer_n():
    """No DTC: the DTC options are refused, as the TDC-mode ADPLL always
    refused them.  They used to be accepted and dropped -- a drift run on an
    integer-N preset returned a clean record with no drift in it."""
    for preset, opts in OPTIONS_REFUSED_ON_INTEGER_N.items():
        for opt in opts:
            with pytest.raises(TypeError, match=f"{opt} needs a DTC"):
                _run_record(preset, None, [opt])
        _run_record(preset, None, [])               # the plain run is fine


# ------------------------------------------------------------------- corners
def _corner_row(preset, **axis):
    from pllsim.corners import Corner, corner_report
    r = corner_report(fd.build(preset), [Corner("x", **axis)])[0]
    return (fd._ns(r.jitter_fs), fd._ns(r.f_ugb_hz), fd._ns(r.pm_deg),
            fd._ns(r.peaking_db), tuple(r.notes), r.error, tuple(r.corner_notes))


def test_every_corner_axis_is_declared():
    from pllsim.corners import Corner
    axes = {f.name for f in dataclasses.fields(Corner)} - {"name"}
    assert axes == set(CORNER_AXES) == set(CORNER_NOTCH)
    assert set(CORNER_WHEN) <= axes
    for axis, (moving, rest) in CORNER_AXES.items():
        assert moving | set(rest) == set(SPEC) and not moving & set(rest), axis
        for why in rest.values():
            assert why in FINDING_IDS or why in WHY or why == "n/a", (axis, why)


def test_corner_axis():
    """Each corner axis on each architecture's report row: it moves where it
    is declared to, and is identical where it is declared not to (finding
    INERT was the 'not' row that should).  The row is everything the report
    returns, the corner's own statements included -- for the supply those
    are all that moves, and they are the point."""
    problems = []
    for arch, (preset, _ds) in SPEC.items():
        for axis, (moving, rest) in CORNER_AXES.items():
            when = CORNER_WHEN.get(axis, {})
            notched = {axis: CORNER_NOTCH[axis]}
            changed = _corner_row(preset, **when, **notched) != _corner_row(preset, **when)
            if arch in moving and not changed:
                problems.append(f"Corner.{axis} no longer moves the {arch} report row")
            if arch not in moving and changed:
                problems.append(f"Corner.{axis} now moves the {arch} report row: declare "
                                f"it (it was {rest[arch]!r})")
            if when and _corner_row(preset, **notched) != _corner_row(preset):
                problems.append(f"Corner.{axis} moves the {arch} row without {when}")
    _fail(problems)


def test_the_supply_axis_says_what_it_did():
    """The vdd axis is kept, and the row states which case it is in.  It was
    finding VDD: a supply in every corner name, and a stock report in which
    it moved nothing and said nothing."""
    assert not [n for n, f in presets.ALL_PRESETS.items() if f().cfg.osc.pushing_hz_v]
    from pllsim.corners import Corner, corner_report, corner_table

    def row(ov, **axes):
        return corner_report(fd.build("cppll_19p2m_4p8g", ov), [Corner("x", **axes)])[0]

    assert row({}).corner_notes == [] and row({}, kvco=1.1).corner_notes == []
    # no pushing: nothing reads the supply, and the row says so
    bare = row({}, vdd=0.9)
    assert bare.jitter_fs == row({}).jitter_fs
    assert len(bare.corner_notes) == 1
    assert "nothing in this configuration reads the supply" in bare.corner_notes[0]
    assert "vdd 0.9 x 1 V nominal (-0.1 V)" in bare.corner_notes[0]
    # pushing, linear law: a static shift the loop tunes out, in so many words
    push = {"osc.pushing_hz_v": "1e7"}
    moved = row(push, vdd=0.9, vdd_nominal_v=1.8)
    assert moved.jitter_fs == row(push).jitter_fs
    assert "osc.f0 moves -1.8 MHz through osc.pushing_hz_v = 1e+07 Hz/V" in moved.corner_notes[0]
    # a nonlinear law is where the shift finally costs something
    both = {**push, "osc.nl1": "0.2"}
    assert row(both, vdd=0.9).jitter_fs != row(both).jitter_fs
    # and the table a person reads carries it, under the columns
    text = corner_table([row({}), bare])
    assert text.splitlines()[-1].startswith("x: vdd 0.9 x 1 V nominal")
    assert "vdd" not in corner_table([row({})])


_OSC_ONLY = {
    "cppll_19p2m_4p8g": {"cp.temp_k": "1e-9", "cp.noise_a2hz": "1e-60",
                         "ref_pn_dbchz": "-300", "div_pn_dbchz": "-300"},
    "sspll_19p2m_4p8g": {"sampler.temp_k": "1e-9", "sampler.gm_noise_a2hz": "1e-60",
                         "ref_pn_dbchz": "-300"},
    "spll_100m_8g": {"sampler.temp_k": "1e-9", "sampler.gm_noise_a2hz": "1e-60",
                     "ref_pn_dbchz": "-300", "div_pn_dbchz": "-300"},
}
"""The oscillator alone: every thermal source off through the temperature,
which leaves the loop itself as it is."""


def _in_band_db(ar, fs, phase, lo, hi, weight=None):
    """Mean PSD of a phase record over the model's, lo..hi [dB]; with
    ``weight`` the model is reshaped first (a predicted transfer ratio)."""
    from pllsim.core.spectrum import phase_psd
    f, s = phase_psd(phase[phase.size // 4:], fs)
    sel = (f >= lo) & (f < hi)
    model = np.interp(f[sel], ar.f, ar.pn_breakdown["total"])
    if weight is not None:
        return float(10 * np.log10(np.mean(model * weight(f[sel])) / np.mean(model)))
    return float(10 * np.log10(np.mean(s[sel]) / np.mean(model)))


def _charge_to_phase_gains(filt, tref, f):
    """Loop gain per unit of everything outside the filter, three ways: the
    control voltage read at the end of the cycle and held (the engines at
    fine_oversample = 1), integrated continuously (a VCO), and the
    continuous-time expression.  All from the filter's own matrices."""
    from scipy.linalg import expm

    from pllsim.blocks.loopfilter import LoopFilter
    lf = LoopFilter(filt, tref)
    n = lf.a.shape[0]
    z = np.exp(2j * np.pi * f * tref)
    hold = lf.charge_tf_z(f) * tref / (z - 1)
    fa = np.zeros((n + 1, n + 1))
    fa[:n, :n] = lf.a
    fa[n, :n] = lf.c
    fd_, ba, e = expm(fa * tref), np.append(lf.b, 0.0), np.eye(n + 1)[n]
    integ = np.array([e @ np.linalg.solve(zz * np.eye(n + 1) - fd_, fd_ @ ba) for zz in z])
    ct = lf.transimpedance(f) / (2j * np.pi * f) / tref
    return hold, integ, ct


def test_sspll_record_is_the_phase_at_the_sampling_instant():
    """What finding SSREC was: the record was the sampled phase advanced one
    period on the frequency just set, without that period's noise, and read
    -2.95 dB under the model below the bandwidth for anything appearing at
    the VCO (57.0 fs against 74.3).  Now the record is the phase the sampler
    saw, and each step of it is the frequency the run reports for that
    period."""
    pll = fd.build("sspll_19p2m_4p8g", _OSC_ONLY["sspll_19p2m_4p8g"])
    c, ar = pll.cfg, pll.analyze()
    sim = pll.simulate(200_000, seed=1)
    fu = ar.loop.f_ugb
    assert _in_band_db(ar, sim.fs, sim.phase_err_out, fu / 10, fu / 2) == pytest.approx(
        0.0, abs=0.3)                                   # +0.05 measured
    quiet = fd.build("sspll_19p2m_4p8g", {}).simulate(
        6_000, seed=1, noise=False, f_start_offset=2e6)
    step = 2 * np.pi * (quiet.freq_out[:-1] - c.fout) / c.fref
    assert np.abs(step).max() > 0.5                     # a real transient: 0.654 rad a period
    assert np.abs(np.diff(quiet.phase_err_out) - step).max() < 1e-9 * np.abs(step).max()


def test_engines_integrate_the_control_voltage():
    """What finding VHOLD was: the kernels read the control voltage at the
    end of the period and held it, which is 0.807 / 0.908 / 0.670 of the loop
    gain an integrating oscillator has on these three (still what
    charge_tf_z gives, and asserted as such so the comparison keeps its
    meaning).  The oscillator alone then read +1.93 and +0.91 dB over the
    model on the CPPLL and SPLL, and the SSPLL's model held too.  Now the
    engine's transfer is the integrating one and all three read the model."""
    for preset, hold_over_integ in (("cppll_19p2m_4p8g", 0.807), ("spll_100m_8g", 0.908),
                                    ("sspll_19p2m_4p8g", 0.670)):
        pll = fd.build(preset, _OSC_ONLY[preset])
        c, ar = pll.cfg, pll.analyze()
        fu = ar.loop.f_ugb
        f = np.array([fu / 10, fu, c.fref / 4])
        hold, integ, ct = _charge_to_phase_gains(c.filt, 1 / c.fref, f)
        assert abs(hold[0] / integ[0]) == pytest.approx(hold_over_integ, abs=0.005), preset
        assert abs(ct[0] / integ[0]) == pytest.approx(1.0, abs=1e-3), preset
        from pllsim.blocks.loopfilter import LoopFilter
        lf = LoopFilter(c.filt, 1 / c.fref)
        z = np.exp(2j * np.pi * f / c.fref)
        mean = lf.charge_mean_tf_z(f) / c.fref / (z - 1)
        assert np.abs(mean / integ - 1).max() < 1e-9, preset
        sim = pll.simulate(200_000, seed=1)
        run = _in_band_db(ar, sim.fs, sim.phase_err_out, fu / 10, fu / 2)
        assert run == pytest.approx(0.0, abs=0.3), (preset, run)


def test_fine_run_is_the_same_loop():
    """What finding FINEDIV was: with fine_oversample > 1 the record
    integrated every sub-sample of the frequency while the divider edge and
    the sampled phase advanced on the last one alone -- two different phases,
    drifting apart: 81.6 -> 487.3 fs on the CPPLL and 56.1 -> 856.6 fs on the
    SSPLL at 4x, oscillator only.  One frequency now serves both."""
    for preset in ("cppll_19p2m_4p8g", "sspll_19p2m_4p8g"):
        ov = _OSC_ONLY[preset]
        coarse = fd.build(preset, ov).simulate(100_000, seed=2)
        fine = fd.build(preset, ov).simulate(100_000, seed=2, fine_oversample=4)
        quiet = fd.build(preset, ov).simulate(100_000, seed=2, fine_oversample=4,
                                              noise=False).jitter_fs
        to_fs = 1e15 / (2 * np.pi * coarse.f0)
        gap = np.std(coarse.phase_err_out[25_000:] - fine.phase_err_out[25_000:]) * to_fs
        assert gap < 0.2 and quiet < 1.0, (preset, gap, quiet)
        assert 0.93 < fine.jitter_fs / coarse.jitter_fs < 1.0, preset


def test_fine_record_interpolates_the_oscillator_between_edges():
    """Finding FINEINTERP.  The oscillator alone: the fine record is short
    of the model by sinc^2(f/fref), the reference-rate record over it by the
    same factor, and the fine jitter reads 5 % under the cycle-rate one."""
    preset = "sspll_19p2m_4p8g"
    pll = fd.build(preset, _OSC_ONLY[preset])
    fref = pll.cfg.fref
    ar = pll.analyze(np.logspace(3, np.log10(2 * fref), 2000))
    coarse = pll.simulate(200_000, seed=1)
    fine = fd.build(preset, _OSC_ONLY[preset]).simulate(200_000, seed=1, fine_oversample=8)

    def over_model(f, s, at):
        sel = (f >= 0.9 * at * fref) & (f < 1.1 * at * fref)
        model = np.interp(f[sel], ar.f, ar.pn_breakdown["total"])
        return float(10 * np.log10(np.mean(s[sel]) / np.mean(model)))

    from pllsim.core.spectrum import phase_psd
    fc, sc = phase_psd(coarse.phase_err_out[50_000:], coarse.fs)
    ff, sf = fine.extra["fine_f_avg"], fine.extra["fine_psd_avg"]
    for at in (0.25, 0.4, 1.5):
        droop = 20 * np.log10(abs(np.sinc(at)))
        assert over_model(ff, sf, at) == pytest.approx(droop, abs=0.5), at
        if at < 0.5:
            assert over_model(fc, sc, at) == pytest.approx(-droop, abs=0.4), at
    assert fine.jitter_fs / coarse.jitter_fs == pytest.approx(0.95, abs=0.02)


def test_ilcm_wraps_about_the_grid_not_the_injection():
    """Finding ILCMWRAP.  A reference that wanders past pi at the output:
    the oscillator follows it, and the kernel counts every cycle a slip
    because it measures the half-turn from the ideal grid."""
    def run(floor):
        ov = {"ref_pn_dbchz": floor, "ref_pn_fc": repr(250e6 / 64), "ref_pn_slope": "30"}
        ar = fd.build("ilcm_250m_12g", ov).analyze()
        sim = fd.build("ilcm_250m_12g", ov).simulate(60_000, seed=1)
        f = sim.f_psd
        m = (f >= 4 * f[0]) & (f < 250e6 / 64)
        model = np.interp(np.log10(f[m]), np.log10(ar.f), ar.pn_breakdown["total"])
        over = float(10 * np.log10(np.mean(sim.s_phi_psd[m]) / np.mean(model)))
        return sim.extra["slips"], float(np.abs(sim.phase_err_out).max()), over

    slips, peak, over = run("-165")
    assert peak > np.pi and slips > 1000 and over > 8.0, (slips, peak, over)
    slips, peak, over = run("-168")
    assert peak < np.pi and slips == 0 and abs(over) < 1.5, (slips, peak, over)


def test_tracking_switches_are_read_through_their_error():
    """WHY 'no-error': the ILCM rows for ftl and timing_cal are silent in
    analyze() on the reference preset only because it has no error for them
    to remove.  Give it one and each switch moves the spur."""
    def spur(ov):
        return fd.build("ilcm_250m_12g", ov).analyze().spurs_analytic.get("inj_spur_ref_offset")

    off_by = {"osc.f0": "11.998e9"}                    # 2 MHz low
    assert spur(off_by) is None and spur({**off_by, "ftl": "false"}) < -30
    offset = {"ftl_det_offset_s": "1e-12"}
    assert spur(offset) < -30 and spur({**offset, "timing_cal": "true"}) is None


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
    assert s == {"fields": 288, "passes": 198, "conditional": 42, "single-domain": 29,
                 "refused": 17, "finding": 0, "skipped": 2, "unused": 11}
    assert s["fields"] == sum(v for k, v in s.items() if k not in ("fields", "unused"))
    assert len(FINDINGS) == 2


if __name__ == "__main__":      # python -m tests.test_field_dial
    print(summary(), file=sys.stderr)
