"""Machinery of the one-step dial audit: steps, readers, runs.

Pure helpers, no declarations and no pytest: ``tests/field_dial_spec.py``
holds what each field is declared to do, ``tests/test_field_dial.py`` checks
it, and ``docs/gen_roadmap.py`` prints the findings from the same table.

A *reader* is a named part of an output.  Each is kept twice: rounded, to
decide that a dial moved it (a last-bit float difference is not a field
acting), and exact, to decide that it did not (bit for bit).

    analyze():   total  loop  spurs  band  notes
    simulate():  run    cal   post

``total`` is the output phase-noise curve; ``loop`` the loop metrics;
``band`` the jitter/IPN over int_band; ``run`` the per-cycle phase,
frequency and control records; ``cal`` the calibration traces; ``post``
what postprocess derives from the record (jitter, spurs, notes, lock time).
"""
from __future__ import annotations

import functools
import math

import numpy as np

from pllsim import presets
from pllsim.guiutil import apply_overrides, enumerate_fields, fmt_value, simulate_kwargs

SEED = 1
N_CYCLES = 4_000
# A bang-bang detector passes a noise change on only when it flips a
# decision, which a +10 % or +1 dB step first does after 1 700-12 900 cycles
# on adpll_bb_100m_10p05g (measured: ref, divider, DTC and BBPD noise fields all
# bit-identical at 4 000).  20 000 reads every one of them.
N_CYCLES_BY_ARCH = {"ADPLL:dtc_bbpd": 20_000}

A_READERS = ("total", "loop", "spurs", "band", "notes")
S_READERS = ("run", "cal", "post")


def label(pll) -> str:
    name = type(pll).__name__
    mode = getattr(pll.cfg, "mode", None)
    return f"{name}:{mode}" if mode else name


# ------------------------------------------------------------------ the step
# What "one notch" is for a field whose stock value is 0 or unset: 10 % of
# nothing is nothing.  Magnitudes a designer would type, not thresholds
# tuned to make something move.
TYPICAL = {
    "osc.pushing_hz_v": 1e6, "osc.pull_lock_range_hz": 2e6,
    "osc.pull_offset_hz": 5e6, "osc.nl1": 0.1, "osc.nl2": 0.05,
    "osc.band_step_hz": 2e8, "cp.leakage_a": 1e-9, "cp.mismatch_pct": 3.0,
    "cp.dead_zone_s": 1e-11, "cp.mismatch_slope_pct_v": 5.0,
    "cp.leakage_slope_a_v": 1e-9, "cp.v_ref": 0.3, "cp.noise_a2hz": 1e-22,
    "sampler.kick_q_c": 1e-15, "sampler.kick_delay_s": 1e-10, "sampler.pulse_delay_s": 1e-10,
    "sampler.gm_noise_a2hz": 1e-22, "ref_doubler_duty_err": 0.02,
    "ftl_det_offset_s": 2e-12, "bb_meta_window_s": 5e-14,
    "kdco_est_error": 0.1, "tdc.gain_error": 0.05, "tdc.dither_lsb": 1.0,
    "tdc.dither_gain_error": 0.05, "q_tank": 10.0, "i_ratio": 0.2,
    "frac.dtc.gain_error_residual": 0.01,
}
# An explicit notch where the generic rule has no meaning for the field.
EXPLICIT = {
    "frac.mash_order": lambda v: "3" if int(v) == 2 else "2",
    "n_bits": lambda v: str(int(v) - 1),
    # one bit less moves the MASH residue by 2^-24 UI, far below one DTC
    # code: half the word is the first notch a run can read
    "bits": lambda v: str(int(v) // 2),
    # the stock shift (60k-100k cycles) lies beyond any cheap run, so +1
    # reads nothing; the notch is a shift the run reaches
    "gear_shift_n": lambda v: "500",
    "dco_dither_order": lambda v: "0" if int(v) else "1",
    "osc.n_bands": lambda v: str(int(v) + 2),
    "cp.pfd_mode": lambda v: "wrap" if v == "clamp" else "clamp",
    "tdc.inl_sin": lambda v: "(2e-13, 1, 0)",
    "frac.dtc.inl_sin": lambda v: "(2e-13, 1, 0)",
    "frac.dtc.inl_poly": lambda v: "(0, 5e-13, -5e-13)",
    "dlf.iir_lambdas": lambda v: "(0.1,)",
    # unset in every preset, and the generic tuple notch is not a table:
    # five points a decade apart, steeper close in, flattening at the top
    "osc.pn_table": lambda v: "10k -80, 100k -105, 1M -127, 10M -147, 100M -155",
}


def step(spec, pll) -> str | None:
    """The field's value one notch on, as form text; None = no notch exists.

    Numbers move 10 % (dB quantities 1 dB), a boolean flips, an enumeration
    takes its next value, an integer its neighbour.  fref keeps the division
    ratio's character by going to half (a 10 % change turns every integer-N
    preset fractional, which is a different field being dialled).
    """
    p, v, k = spec.path, spec.value, spec.kind
    leaf = p.rsplit(".", 1)[-1]
    for key in (p, leaf):
        if key in EXPLICIT:
            return EXPLICIT[key](v)
    if k == "str":
        return None
    if p == "fref":
        return fmt_value(v / 2)
    if p == "fout":
        return fmt_value(v * 2)
    if p in ("osc.v_min", "osc.v_max"):
        # one notch inside the point the loop needs: the smallest step that
        # makes the limit bind
        v_op = pll.cfg.osc.v_for(pll.cfg.fout)
        d = max(abs(v_op) * 0.01, 0.01)
        return repr(v_op + d if p.endswith("min") else v_op - d)
    if k == "bool":
        return fmt_value(not v)
    if k == "int":
        return str(int(v) + 1)
    if k == "tuple":
        return fmt_value(tuple(x * 1.1 if x else 1e3 for x in v)) if v else "(0.1,)"
    if v is None or v == 0:
        if p in TYPICAL:
            return repr(TYPICAL[p])
        if leaf.endswith("jitter_rms_s"):
            return "1e-12"
        if leaf.endswith("dbchz"):
            return "-150.0"
        if leaf.endswith("_fc"):
            return "1e5"
        return "1e-3"
    if leaf.endswith("dbchz"):
        return repr(v + 1.0)
    if leaf.endswith("_fc") or leaf == "pn_f1f3":
        return repr(v * 2.0)          # a flicker corner moves in octaves
    return repr(v * 1.1)


# --------------------------------------------------------------- the readers
def _ns(x):
    if x is None:
        return None
    x = float(x)
    return None if math.isnan(x) else x


def _r(x, nd):
    x = _ns(x)
    return None if x is None else round(x, nd)


def analyze_parts(ar) -> dict[str, tuple]:
    """reader -> (rounded, exact).  NaN compares equal to NaN: the ILCM and
    MDLL report a NaN phase margin, and nan != nan made the older
    field-sensitivity gate count every one of their fields as moved."""
    tot = np.asarray(ar.pn_breakdown["total"], dtype=float)
    terms = tuple(sorted(k for k in ar.pn_breakdown if k != "total"))
    lm = ar.loop
    loop_vals = (lm.f_ugb, lm.pm_deg, lm.gm_db, lm.f_3db, lm.peaking_db)
    spurs = tuple(sorted(ar.spurs_analytic.items()))
    return {
        "total": ((np.round(10 * np.log10(tot + 1e-300), 6).tobytes(), terms),
                  (tot.tobytes(), terms)),
        "loop": (tuple(_r(v, 6) for v in loop_vals) + (lm.n_crossings,),
                 tuple(_ns(v) for v in loop_vals) + (lm.n_crossings,)),
        "spurs": (tuple((k, _r(v, 6)) for k, v in spurs),
                  tuple((k, _ns(v)) for k, v in spurs)),
        "band": ((_r(ar.jitter_fs, 9), _r(ar.ipn_dbc, 9)),
                 (_ns(ar.jitter_fs), _ns(ar.ipn_dbc))),
        "notes": (tuple(ar.notes), tuple(ar.notes)),
    }


def simulate_parts(sim) -> dict[str, tuple]:
    rec = (np.asarray(sim.phase_err_out, float), np.asarray(sim.freq_out, float),
           np.asarray(sim.ctrl, float))
    cal = tuple((k, np.asarray(v, dtype=float)) for k, v in sorted(sim.cal_traces.items()))
    spurs = tuple(sorted(sim.spurs_fft.items()))
    return {
        "run": ((np.round(rec[0], 12).tobytes(), np.round(rec[1], 6).tobytes(),
                 np.round(rec[2], 9).tobytes()),
                tuple(a.tobytes() for a in rec)),
        "cal": (tuple((k, np.round(v, 12).tobytes()) for k, v in cal),
                tuple((k, v.tobytes()) for k, v in cal)),
        "post": ((_r(sim.jitter_fs, 9), tuple((round(k, 3), _r(v, 6)) for k, v in spurs),
                  tuple(sim.notes), sim.lock_time_s),
                 (_ns(sim.jitter_fs), tuple((k, _ns(v)) for k, v in spurs),
                  tuple(sim.notes), sim.lock_time_s)),
    }


def moved(a: dict, b: dict) -> list[str]:
    """Readers whose rounded value differs."""
    return [k for k in a if a[k][0] != b[k][0]]


def changed_at_all(a: dict, b: dict) -> list[str]:
    """Readers whose exact value differs: the bit-for-bit test."""
    return [k for k in a if a[k][1] != b[k][1]]


# ------------------------------------------------------------------ the runs
def resolve(preset: str, overrides: dict[str, str] | None) -> dict[str, str]:
    """Overrides with "@<delta>" values turned into stock value + delta, so
    a condition can say "the target one band up" for any preset."""
    out = dict(overrides or {})
    rel = {k: v for k, v in out.items() if isinstance(v, str) and v.startswith("@")}
    if rel:
        stock = {s.path: s.value for s in enumerate_fields(presets.ALL_PRESETS[preset]().cfg)}
        for k, v in rel.items():
            out[k] = repr(float(stock[k]) + float(v[1:]))
    return out


def build(preset: str, overrides: dict[str, str] | None = None):
    """The preset as a form holds it, with ``overrides`` applied.

    Always through apply_overrides, even with nothing to apply, so the
    baseline and every dialled configuration take the same path.  That
    mattered until 2026-12: apply_overrides re-derived frac.frac on every
    edit and a fractional preset differed from itself, bit for bit, before
    the field under test had done anything.  It now keeps a fraction that
    already matches the plan; the same-path rule stays as the safe default.
    """
    pll = presets.ALL_PRESETS[preset]()
    apply_overrides(pll.cfg, resolve(preset, overrides))
    return pll


def n_cycles(pll, ctx: dict | None = None) -> int:
    if ctx and "n_cycles" in ctx:
        return int(ctx["n_cycles"])
    return N_CYCLES_BY_ARCH.get(label(pll), N_CYCLES)


def run_simulate(pll, ctx: dict | None = None):
    """A short seeded run.  ``ctx`` carries run options (the start offset
    under its engine-neutral name, supply_ripple, fine_oversample, ...)."""
    ctx = dict(ctx or {})
    n = n_cycles(pll, ctx)
    ctx.pop("n_cycles", None)
    neutral = {k: ctx.pop(k) for k in ("f_start_offset", "dtc_gain_init_error",
                                       "fine_oversample") if k in ctx}
    kw = simulate_kwargs(pll, seed=SEED, **neutral)
    kw.update(ctx)
    return pll.simulate(n, **kw)


def _freeze(d: dict | None) -> tuple:
    return tuple(sorted((k, repr(v)) for k, v in (d or {}).items()))


@functools.cache
def _baseline(preset: str, when: tuple, ctx: tuple):
    w = {k: eval(v) for k, v in when}          # noqa: S307 - our own reprs
    c = {k: eval(v) for k, v in ctx}           # noqa: S307
    pll = build(preset, w)
    return analyze_parts(pll.analyze()), simulate_parts(run_simulate(build(preset, w), c))


def baseline(preset: str, when: dict | None = None, ctx: dict | None = None):
    """(analyze parts, simulate parts) of the preset with ``when`` applied."""
    return _baseline(preset, _freeze(when), _freeze(ctx))


def dialled(preset: str, path: str, value: str, when: dict | None = None,
            ctx: dict | None = None):
    """Same, with ``path`` one notch on.  Raises what the config raises."""
    ov = dict(when or {})
    ov[path] = value
    pll = build(preset, ov)
    return analyze_parts(pll.analyze()), simulate_parts(run_simulate(build(preset, ov), ctx))


def field_specs(preset: str, when: dict | None = None) -> dict[str, object]:
    return {s.path: s for s in enumerate_fields(build(preset, when).cfg)}


def notch(preset: str, path: str, when: dict | None = None) -> str | None:
    """The field's next value, taken at the conditioned configuration."""
    pll = build(preset, when)
    return step(field_specs(preset, when)[path], pll)
