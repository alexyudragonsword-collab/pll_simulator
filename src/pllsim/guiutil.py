"""GUI-support logic with no GUI dependency (unit-testable).

The Streamlit app (gui/) auto-generates parameter forms from the Config
dataclass trees.  This module provides the introspection: enumerate a
config's editable fields (flattened, dot-paths into nested dataclasses),
annotate them with units/labels, and apply string-valued overrides back
onto a fresh config.  Calibrator objects (SignSignLMS/LMSGainCal) carry
state, so they are rebuilt from their numeric parameters on every apply.
"""
from __future__ import annotations

import dataclasses
import inspect
import math
import re
from dataclasses import dataclass
from typing import Any

import numpy as np

from . import presets
from .arch.base import start_offset_kwarg

# fields never shown in forms (derived/rebuilt/complex)
_SKIP = {"trace", "lut", "counts"}

# Paths that are derived, not inputs.  frac.frac is fully determined by the
# frequency plan -- the divider locks at (n_int + frac)*fref, so the only
# self-consistent value is (fout/fref) % 1 -- and offering it as an input is
# offering a contradiction (a phone found this: editing fref alone left the
# stale fraction pointing 13 MHz away).  apply_overrides re-derives it after
# every edit; the config-level mismatch refusal stays as the backstop for
# code that assembles configs by hand.
_DERIVED_PATHS = {"frac.frac"}

# form-section heading per config subtree (key = first dot-path component).
# One source for every form that groups by subtree: the web GUI and the app
# bridge both read it, so a new sub-config named here appears in both.
GROUP_LABELS = {
    "": ("环路 / 顶层", "Loop / top level"),
    "osc": ("振荡器", "Oscillator"),
    "cp": ("电荷泵", "Charge pump"),
    "sampler": ("采样器", "Sampler"),
    "filt": ("环路滤波器", "Loop filter"),
    "tdc": ("TDC", "TDC"),
    "dlf": ("数字环路滤波器", "Digital loop filter"),
    "frac": ("小数N / DTC / 校准", "Fractional-N / DTC / cal"),
}

# field name -> (unit, zh label, en label); unlisted fields show raw names
FIELD_INFO = {
    "fref": ("Hz", "参考频率", "reference frequency"),
    "fout": ("Hz", "输出频率", "output frequency"),
    "ref_pn_dbchz": ("dBc/Hz", "参考噪声底", "reference PN floor"),
    "ref_pn_fc": ("Hz", "参考闪烁拐角", "reference flicker corner"),
    "ref_pn_slope": ("dB/dec", "参考近端斜率（拐角以下）", "reference close-in slope (below the corner)"),
    "div_pn_dbchz": ("dBc/Hz", "分频器噪声底", "divider PN floor"),
    "div_pn_fc": ("Hz", "分频器闪烁拐角", "divider flicker corner"),
    "int_band": ("Hz,Hz", "积分带", "integration band"),
    "f0": ("Hz", "自由振荡频率", "free-running frequency"),
    "gain": ("Hz/V | Hz/LSB", "调谐增益", "tuning gain"),
    "pn_dbchz": ("dBc/Hz", "相噪@偏移", "PN at spot offset"),
    "pn_foffset": ("Hz", "相噪偏移点", "PN spot offset"),
    "pn_f1f3": ("Hz", "1/f^3 拐角", "1/f^3 corner"),
    "pn_floor_dbchz": ("dBc/Hz", "相噪底", "PN floor"),
    "pn_table": ("Hz, dBc/Hz",
                 "相噪表：10k -95, 100k -118 …（替代上面四项）",
                 "PN table: 10k -95, 100k -118 ... (replaces the four above)"),
    "nl1": ("1/V", "Kvco 一阶非线性", "Kvco 1st-order nonlinearity"),
    "nl2": ("1/V^2", "Kvco 二阶非线性", "Kvco 2nd-order nonlinearity"),
    "n_bands": ("", "粗调频段数", "coarse bands"),
    "band_step_hz": ("Hz", "频段间距", "band step"),
    "v_min": ("V", "控制电压下限（空=不限）", "control-voltage min (blank = none)"),
    "v_max": ("V", "控制电压上限（空=不限）", "control-voltage max (blank = none)"),
    "noise_a2hz": ("A^2/Hz", "CP 电流噪声（空=默认）",
                   "CP current noise (blank = default)"),
    "gm_noise_a2hz": ("A^2/Hz", "gm 电流噪声（空=默认）",
                      "gm current noise (blank = default)"),
    "pushing_hz_v": ("Hz/V", "电源推频", "supply pushing"),
    "icp": ("A", "CP 电流", "charge-pump current"),
    "mismatch_pct": ("%", "上下电流失配", "up/down mismatch"),
    "leakage_a": ("A", "泄漏电流", "leakage"),
    "t_reset": ("s", "PFD 复位时间", "PFD reset time"),
    "c1": ("F", "滤波 C1", "filter C1"),
    "r2": ("Ohm", "滤波 R2", "filter R2"),
    "c2": ("F", "滤波 C2", "filter C2"),
    "r3": ("Ohm", "滤波 R3", "filter R3"),
    "c3": ("F", "滤波 C3", "filter C3"),
    "amp_v": ("V", "采样摆幅", "sampled amplitude"),
    "c_samp": ("F", "采样电容", "sampling cap"),
    "gm": ("S", "跨导", "transconductance"),
    "pulse_width": ("s", "采样脉宽", "pulse width"),
    "pedestal_v": ("V", "基座误差", "pedestal error"),
    "t_res": ("s", "分辨率 LSB", "resolution LSB"),
    "n_bits": ("bit", "位数", "bits"),
    "jitter_rms_s": ("s", "附加抖动", "additive jitter"),
    "gain_error_residual": ("", "DTC 增益误差（无增益 LMS 时保留）",
                            "DTC gain error (kept when no gain LMS adapts)"),
    "frac": ("", "小数字", "fractional word"),
    "mash_order": ("", "MASH 阶数", "MASH order"),
    "bits": ("bit", "累加器位宽", "accumulator bits"),
    "alpha": ("", "DLF 比例", "DLF proportional"),
    "rho": ("", "DLF 积分", "DLF integral"),
    "iir_lambdas": ("", "IIR 系数", "IIR lambdas"),
    "bb_jitter_rms_s": ("s", "BBPD 输入抖动", "BBPD input jitter"),
    "kdco_est_error": ("", "KDCO 估计误差", "KDCO estimate error"),
    "dco_dither_order": ("", "DCO 抖动阶数", "DCO dither order"),
    "fll_i": ("A", "FLL 电流", "FLL current"),
    "fll_window": ("cyc", "FLL 测量窗", "FLL window"),
    "fll_engage": ("Hz", "FLL 接入阈值", "FLL engage"),
    "fll_release": ("Hz", "FLL 释放阈值", "FLL release"),
    "beta": ("", "注入强度", "injection strength"),
    "q_tank": ("", "谐振腔 Q", "tank Q"),
    "i_ratio": ("", "注入电流比", "injection current ratio"),
    "inj_jitter_rms_s": ("s", "注入沿抖动", "injection edge jitter"),
    "ftl_f_lsb": ("Hz", "FTL 频率 LSB", "FTL frequency LSB"),
    "mux_jitter_rms_s": ("s", "MUX 抖动", "mux jitter"),
    "mu": ("", "LMS 步长", "LMS mu"),
    "mu_final": ("", "换挡后步长", "post-gear-shift mu"),
    "gear_shift_n": ("cyc", "换挡时刻", "gear-shift cycle"),
    "mode": ("", "工作模式", "mode"),
    # --- impairments and second-order knobs.  These were showing their raw
    # field names in both GUIs, which is the same defect as a missing unit:
    # a box labelled "kick_q_c" tells a user nothing about what to type.
    "flicker_corner": ("Hz", "CP 闪烁拐角", "CP flicker corner"),
    "mismatch_slope_pct_v": ("%/V", "失配随控制电压斜率",
                             "mismatch vs control voltage"),
    "leakage_slope_a_v": ("A/V", "泄漏随控制电压斜率",
                          "leakage vs control voltage"),
    "v_ref": ("V", "失配/泄漏的参考控制电压",
              "control voltage where mismatch/leakage are quoted"),
    "dead_zone_s": ("s", "PFD 死区", "PFD dead zone"),
    "pfd_mode": ("", "PFD 越界行为（clamp/wrap）",
                 "PFD out-of-range behaviour (clamp/wrap)"),
    "gain_error": ("", "TDC 增益误差（环路不知情）",
                   "TDC gain error (unknown to the loop)"),
    "inl_sin": ("s,cyc,rad", "正弦 INL（幅度, 周期数, 相位）",
                "sine INL (amplitude, cycles, phase)"),
    "dither_lsb": ("LSB", "扣除式 dither 宽度（0=关）",
                   "subtractive dither width (0 = off)"),
    "dither_gain_error": ("", "dither DTC 增益误差",
                          "dither DTC gain error"),
    "inl_poly": ("", "多项式 INL 系数", "polynomial INL coefficients"),
    "pull_lock_range_hz": ("Hz", "注入锁定范围 f_L", "injection lock range f_L"),
    "pull_offset_hz": ("Hz", "干扰源频偏", "aggressor offset"),
    "kick_q_c": ("C", "采样时钟馈通电荷", "sampling-clock kickback charge"),
    # what the engine does, and has always done: the kickback lands first and
    # the gm pulse this long after it.  The label used to say the opposite
    # ("kickback delay from the sampling instant").
    "kick_delay_s": ("s", "馈通比 gm 脉冲提前的时间",
                     "kickback lead over the gm pulse"),
    "pulse_delay_s": ("s", "gm 脉冲相对采样时刻的延迟（环路延迟）",
                      "gm pulse delay from the sampling instant (loop delay)"),
    "temp_k": ("K", "温度（环路各热噪声源：鉴相器与滤波电阻）",
               "temperature (the loop's thermal sources: detector and "
               "filter resistors)"),
    "bb_meta_window_s": ("s", "BBPD 亚稳态窗口", "BBPD metastability window"),
    "ref_doubler_duty_err": ("", "参考倍频器占空比误差",
                             "reference-doubler duty error"),
    "retime_jitter_rms_s": ("s", "重定时抖动", "retiming jitter"),
    "divider_retimed": ("", "分频器重定时", "divider retimed on a VCO edge"),
    "ftl": ("", "启用 FTL", "FTL enabled"),
    "timing_cal": ("", "注入时序校准", "injection timing calibration"),
    "ftl_mu": ("", "FTL 步长", "FTL step size"),
    "ftl_det_offset_s": ("s", "FTL 鉴频器失调", "FTL detector offset"),
    "timing_cal_step_s": ("s", "注入时序校准步长", "injection timing cal step"),
    "tune_ki_lsb": ("LSB", "MDLL 调谐积分增益", "MDLL tuning integral gain"),
}


@dataclass
class FieldSpec:
    path: str          # dot path, e.g. "osc.pn_dbchz"
    value: object
    kind: str          # "float" | "int" | "str" | "tuple" | "bool"
    unit: str = ""
    label_zh: str = ""
    label_en: str = ""
    optional: bool = False   # None is a legal value (form shows it blank)


def _is_calibrator(obj) -> bool:
    return hasattr(obj, "step") and hasattr(obj, "mu")


_SCALAR_KINDS = {"float": "float", "int": "int", "str": "str",
                 "tuple": "tuple"}


def _kind_from_annotation(ann) -> str | None:
    """Kind of an ``X | None`` field that currently holds None.

    A None value carries no type, so optional scalars (OscConfig.v_min/v_max,
    the noise overrides) would otherwise be invisible to the forms — which is
    exactly the class of knob a GUI user most needs to be able to set.  Only
    plain scalar unions are accepted; ``FracConfig | None`` and friends stay
    out, since a form cannot build a sub-config from a text box.
    """
    ann = ann if isinstance(ann, str) else getattr(ann, "__name__", str(ann))
    parts = [p.strip().strip("'\"") for p in ann.split("|")]
    if "None" not in parts:
        return None
    kinds = {_SCALAR_KINDS[p] for p in parts
             if p in _SCALAR_KINDS} | {_SCALAR_KINDS["tuple"]
                                       for p in parts
                                       if p.startswith("tuple[")}
    return kinds.pop() if len(kinds) == 1 else None


def unused_fields(cfg) -> dict[str, str]:
    """{form path: reason} for the fields this configuration's engine can
    never use -- what its config class declares in ``unused_fields()``.

    An oscillator gain on a loop that evaluates no tuning law, a bang-bang
    detector's jitter on a TDC loop: the dataclasses are shared between
    architectures, so the fields exist, and one notch on any of them left
    analyze(), simulate() and the export bit-identical (dial audit, INERT).
    A box that reads correctly and does nothing is this project's oldest
    defect, so the forms do not show them.
    """
    declared = getattr(cfg, "unused_fields", None)
    return dict(declared()) if declared is not None else {}


def enumerate_fields(cfg, prefix: str = "", *,
                     unused: bool = False) -> list[FieldSpec]:
    """Flatten a config dataclass tree into editable field specs.

    Fields the engine can never use (``unused_fields``) are left out: this
    list is the three forms, the config file and the reference page.
    ``unused=True`` keeps them, for the two callers that must still
    recognise one -- a config file written before they were hidden, and the
    refusal of an explicit edit.
    """
    out = _enumerate(cfg, prefix)
    if unused or prefix:
        return out
    skip = unused_fields(cfg)
    return [s for s in out if s.path not in skip]


#: Config fields a form cannot set, other than the ones an architecture
#: declares unused -- by path, with what to do instead.  off_form_fields()
#: refuses a field that is in neither, so a new one cannot be added to a
#: config and be reachable from nowhere without this table saying so.
_OFF_FORM = {
    "frac.frac": "derived: re-computed from fout/fref after every edit, so "
                 "the divider always locks at fout",
    "frac": "a whole sub-config, absent (None) on an integer-N preset: a "
            "form edits fields and cannot build one -- start from a "
            "fractional preset",
    "tdc": "a whole sub-config, absent (None) in dtc_bbpd mode, which has no "
           "TDC -- start from a TDC preset",
    "lock_detect": "an object, set in code: cfg.lock_detect = "
                   "blocks.lockdetect.LockDetectConfig(window_s, count=64, "
                   "down_weight=4); simulate() then returns "
                   "extra['lock_detect'] and extra['lock_detect_time_s'] "
                   "(CPPLL only)",
    "frac.dtc_lut_cal": "the DTC INL calibrator, an object: on a CPPLL, set "
                        "in code -- cfg.frac.dtc_lut_cal = "
                        "calibration.lms.LUTCal(k, lo, hi, mu); every other "
                        "architecture refuses one",
}


def off_form_fields(cfg) -> dict[str, str]:
    """{path: reason} for every field of this config tree that no form,
    config file or ``--set`` can reach: the ones the architecture declares
    unused, and the ones in ``_OFF_FORM``.

    The reference page is generated from enumerate_fields, so before this a
    field outside it was documented nowhere -- and the page's generator
    carried a ``lock_detect`` heading that could never render (dial audit,
    INV).  A field found here with no recorded reason raises: the page and
    the code may not disagree silently again.
    """
    forms = {s.path for s in enumerate_fields(cfg)}
    unused = unused_fields(cfg)
    out: dict[str, str] = {}

    def walk(c, prefix):
        for f in dataclasses.fields(c):
            v = getattr(c, f.name)
            path = f"{prefix}{f.name}"
            sub = dataclasses.is_dataclass(v) and not isinstance(v, type)
            if sub:
                walk(v, f"{path}.")
            if path in forms or sub or _is_calibrator(v) or \
                    any(q.startswith(path + ".") for q in forms):
                continue
            if path in unused:
                out[path] = "unused here: " + unused[path]
            elif path in _OFF_FORM:
                out[path] = _OFF_FORM[path]
            else:
                raise KeyError(
                    f"{type(cfg).__name__} field {path} is in no form and "
                    "has no reason in guiutil._OFF_FORM or the config's "
                    "unused_fields()")
    walk(cfg, "")
    return out


def _enumerate(cfg, prefix: str = "") -> list[FieldSpec]:
    out: list[FieldSpec] = []
    for f in dataclasses.fields(cfg):
        if f.name in _SKIP:
            continue
        v = getattr(cfg, f.name)
        path = f"{prefix}{f.name}"
        if path in _DERIVED_PATHS:
            continue
        if v is None:
            kind = _kind_from_annotation(f.type)
            if kind is None:
                continue
            info = FIELD_INFO.get(f.name, ("", f.name, f.name))
            out.append(FieldSpec(path, None, kind, info[0], info[1], info[2],
                                 optional=True))
            continue
        if dataclasses.is_dataclass(v):
            out += _enumerate(v, prefix=f"{path}.")
            continue
        if f.name == "pn_table" and v is not None:
            # the field holds whatever shape it was given -- two columns
            # from fit.load_pn_csv, a flat run from a form box: the forms
            # and the config file show it one way, as sorted pairs
            v = cfg.table_points_pairs()
        if _is_calibrator(v):
            for p in ("mu", "gear_shift_n", "mu_final"):
                pv = getattr(v, p, None)
                if pv is not None:
                    info = FIELD_INFO.get(p, ("", p, p))
                    kind = "int" if p == "gear_shift_n" else "float"
                    out.append(FieldSpec(f"{path}.{p}", pv, kind,
                                         info[0], info[1], info[2]))
            continue
        if callable(v):
            continue
        if isinstance(v, bool):
            # a bool used to be skipped here, which made divider_retimed
            # (a few-dB effect) and the ILCM's FTL unsettable from every
            # form -- the "reads correctly and does nothing" class, at the
            # form layer
            kind = "bool"
        elif isinstance(v, int):
            kind = "int"
        elif isinstance(v, float):
            kind = "float"
        elif isinstance(v, tuple):
            kind = "tuple"
        elif isinstance(v, str):
            kind = "str"
        else:
            continue
        info = FIELD_INFO.get(f.name, ("", f.name, f.name))
        out.append(FieldSpec(path, v, kind, info[0], info[1], info[2],
                             optional=_kind_from_annotation(f.type) is not None))
    return out


# SI prefixes a designer types: 19.2M, 680p, 100k, 2u.  Case matters where
# it must (m/M); k and K are both kilo because keyboards disagree.
_SI = {"y": -24, "z": -21, "a": -18, "f": -15, "p": -12, "n": -9, "u": -6,
       "\u00b5": -6, "\u03bc": -6, "m": -3, "k": 3, "K": 3, "M": 6, "G": 9,
       "T": 12, "P": 15, "E": 18}
_UNITS = ("Hz", "hz", "V", "A", "F", "s", "\u03a9", "ohm")
_NUM = re.compile(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)\s*([a-zA-Z\u00b5\u03bc]?)$")


def parse_number(text: str) -> float:
    """A float from what a designer types: '1.92e7', '19.2M', '680p', '2ms',
    '3MHz', '100 k'.  A trailing unit (Hz, V, A, F, s, ohm) is dropped; the
    SI prefix scales.  Exact for decimal input: '15.625m' is the same float
    as '0.015625', so a form round trip cannot move a value by an ULP.
    """
    t = str(text).strip()
    for u in sorted(_UNITS, key=len, reverse=True):
        if t.endswith(u) and len(t) > len(u):
            t = t[:-len(u)].rstrip()
            break
    m = _NUM.match(t)
    if m is None:
        return float(t)          # let float() raise its own message
    mant, pre = m.group(1), m.group(2)
    if not pre:
        return float(mant)
    if pre not in _SI:
        raise ValueError(f"unknown SI prefix {pre!r} in {text!r}")
    # scale the decimal string, not the float: "6.8e-10" and "680p" must be
    # the same float, which multiplying by 1e-12 does not guarantee
    if "e" in mant.lower():
        base, exp = re.split("[eE]", mant)
        return float(f"{base}e{int(exp) + _SI[pre]}")
    return float(f"{mant}e{_SI[pre]}")


def parse_value(text: str, kind: str):
    """Parse a form string back to the field's type ('1e-12', '19.2M',
    '(10k, 100M)').

    A blank box means None — how an optional field is cleared from a form.
    """
    text = str(text).strip()
    if not text:
        return None
    if kind == "float":
        return parse_number(text)
    if kind == "bool":
        low = text.lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"not a boolean: {text!r}")
    if kind == "int":
        return int(round(parse_number(text)))
    if kind == "tuple":
        # ';' too: a table pasted from a CSV comes with whatever the
        # instrument separates columns by
        parts = [p for p in text.replace("(", "").replace(")", "")
                 .replace(",", " ").replace(";", " ").split() if p]
        return tuple(parse_number(p) for p in parts)
    return text


def apply_overrides(cfg, overrides: dict[str, str], *,
                    from_file: bool = False):
    """Apply {dot.path: string} overrides in place; calibrators rebuilt.

    An edit to a field this configuration's engine never reads
    (``unused_fields``) is refused with the reason: typed by hand it is a
    request that cannot act.  ``from_file=True`` is the config-file loader:
    a file is a dump of a whole form, and one written before those fields
    were hidden carries them without anyone having asked for anything, so
    there they are applied as they always were.
    """
    specs = {s.path: s for s in enumerate_fields(cfg, unused=True)}
    skip = {} if from_file else unused_fields(cfg)
    for path, text in overrides.items():
        if path not in specs:
            raise KeyError(f"unknown field {path}")
        if path in skip:
            raise ValueError(f"{path} is not used by this "
                             f"{type(cfg).__name__}: {skip[path]}")
        val = parse_value(text, specs[path].kind)
        if val is None and not specs[path].optional:
            raise ValueError(f"{path} cannot be blank")
        obj = cfg
        parts = path.split(".")
        for p in parts[:-1]:
            obj = getattr(obj, p)
        setattr(obj, parts[-1], val)
    # rebuild any calibrators so state never leaks between runs
    _rebuild_calibrators(cfg)
    # the divider follows the frequency plan: frac is derived, never typed
    _derive_fraction(cfg)
    # setattr slips past __post_init__, so edits could assemble exactly the
    # combinations construction refuses -- fref alone on a fractional preset
    # leaves the divider locking MHz away from fout, and the unlocked loop
    # reads as hundreds of ps of "jitter" with nothing saying why
    _revalidate(cfg)
    return cfg


# ------------------------------------------------- shared page recipes
# The web page, the Qt page and the phone bridge used to each carry their
# own copy of these two experiments (eight bare "+4000"s between them).
# One recipe here, the three surfaces render it.

#: cycles discarded after the settling window before the EVM is read: the
#: loop's response to the first symbols of the trajectory is a transient,
#: not modulation error
MOD_SKIP_CYCLES = 4000


@dataclass
class ModulationRun:
    """Two-point GMSK modulation with a gain-path mismatch, and its EVM."""

    evm: dict
    sim: Any
    mod: np.ndarray
    ideal: np.ndarray
    settle: int
    fref: float
    bit_rate_hz: float

    @property
    def sps(self) -> float:
        return self.fref / self.bit_rate_hz

    @property
    def sps_ok(self) -> bool:
        # < 8 samples/symbol: the per-ref-cycle grid floors the comparison
        # against the continuous ideal; only the mismatch trend is real then
        return self.sps >= 8

    @property
    def skip(self) -> int:
        return self.settle + MOD_SKIP_CYCLES


def modulation_run(pll, bit_rate_hz: float, dp_err: float = 0.0,
                   n_cycles: int = 100_000, seed: int = 2) -> ModulationRun:
    from .modulation import evm, gmsk_trajectory, prbs
    fref = pll.cfg.fref
    n_cyc = int(n_cycles)
    settle = max(50_000, n_cyc // 3)
    if n_cyc - settle < 8_000:
        raise ValueError(f"{n_cyc} cycles leaves only {n_cyc - settle} after "
                         f"the {settle}-cycle settling window; raise cycles")
    bits = prbs(max(64, int((n_cyc - settle) * bit_rate_hz / fref) - 20), seed=7)
    fdev, _ = gmsk_trajectory(bits, fref, bit_rate_hz)
    mod = np.zeros(n_cyc)
    mod[settle:settle + min(fdev.size, n_cyc - settle)] = fdev[: n_cyc - settle]
    ideal = 2 * np.pi * np.cumsum(mod) / fref
    # two-point-modulation kwargs only exist on the engines that can inject
    # them; the dict keeps the call site honest to mypy
    mod_kw: dict[str, Any] = {"mod_freq": mod, "mod_dp_gain": 1.0 + dp_err}
    sim = pll.simulate(n_cyc, seed=int(seed), **mod_kw)
    skip = settle + MOD_SKIP_CYCLES
    e = evm(sim.phase_err_out[skip:], ideal[skip:])
    return ModulationRun(e, sim, mod, ideal, settle, fref, bit_rate_hz)


def modulation_axes(run: ModulationRun, a_traj, a_err) -> None:
    """Draw the trajectory window and the detrended phase error."""
    k = run.skip
    sl = slice(k, k + int(40 * run.sps))
    a_traj.plot(run.sim.t[sl] * 1e6, run.mod[sl] / 1e6)
    a_traj.set_xlabel("t [us]")
    a_traj.set_ylabel("freq dev [MHz]")
    a_traj.grid(alpha=0.3)
    d = run.sim.phase_err_out[k:] - run.ideal[k:]
    x = np.arange(d.size)
    d = d - np.polyval(np.polyfit(x, d, 1), x)
    a_err.plot(run.sim.t[k:] * 1e3, np.degrees(d), lw=0.5)
    a_err.set_xlabel("t [ms]")
    a_err.set_ylabel("phase error [deg]")
    a_err.grid(alpha=0.3)


@dataclass
class DriftRun:
    """Background DTC-gain calibration tracking an accelerated gain ramp."""

    sim: Any
    drift: np.ndarray
    lag: np.ndarray
    spur_table: dict
    mu_final: float
    rate: float
    fref: float
    start: int

    @property
    def rate_over_mu(self) -> float:
        # the sign-sign slew wall is rate == mu_final
        return self.rate / self.mu_final

    @property
    def peak_lag(self) -> float:
        return float(self.lag[-1])

    @property
    def lag_spur_dbc(self) -> float | None:
        return max(self.spur_table.values()) if self.spur_table else None


def drift_precheck(pll, eps_total: float, ramp_cycles: int) -> tuple[float, float]:
    """(rate per cycle, mu_final) -- the rate-vs-mu precheck shown before a run."""
    frac = getattr(pll.cfg, "frac", None)
    if frac is None or frac.dtc_cal is None:
        raise TypeError(f"{type(pll).__name__} has no DTC gain calibrator to drift")
    mu_final = frac.dtc_cal.mu_final or frac.dtc_cal.mu
    return eps_total / int(ramp_cycles), float(mu_final)


def drift_run(pll, eps_total: float = 0.03, ramp_cycles: int = 60_000,
              ramp_start: int = 80_000, seed: int = 3) -> DriftRun:
    from .arch.base import dtc_t_target_of
    from .core.dtcspurs import dtc_spur_table
    rate, mu_final = drift_precheck(pll, eps_total, ramp_cycles)
    n_ramp, start = int(ramp_cycles), int(ramp_start)
    n = start + n_ramp
    cal = pll.cfg.frac.dtc_cal
    # the gear shift must have happened before the ramp starts, or the
    # ramp measures the acquisition step size instead of the tracking one
    cal.gear_shift_n = min(cal.gear_shift_n or 40_000, start // 2)
    drift = np.zeros(n)
    drift[start:] = eps_total * np.arange(n_ramp) / n_ramp
    drift_kw: dict[str, Any] = {"dtc_gain_drift": drift}
    sim = pll.simulate(n, seed=int(seed), **drift_kw)
    g = sim.cal_traces["dtc_gain"]
    lag = np.abs(g * (1.0 + drift) - 1.0)
    c = pll.cfg
    tab = dtc_spur_table(c.frac, dtc_t_target_of(pll), c.fref, c.fout,
                         gain_eps=float(lag[-1]))
    return DriftRun(sim, drift, lag, tab, mu_final, rate, float(c.fref), start)


def drift_axes(run: DriftRun, ax) -> None:
    t_ms = (np.arange(run.lag.size) - run.start) / run.fref * 1e3
    ax.plot(t_ms, run.lag * 100, lw=0.9, label="tracking lag")
    ax.plot(t_ms, run.drift * 100, "--", lw=0.9, label="true drift")
    ax.set_xlabel("time from ramp start [ms]")
    ax.set_ylabel("[%]")
    ax.legend()
    ax.grid(alpha=0.3)


# ------------------------------------------------------------ config files

CONFIG_FORMAT = "pllsim-config/1"


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("pllsim")
    except Exception:                                    # noqa: BLE001
        return "0+unknown"


def config_to_dict(pll, preset: str) -> dict:
    """Everything the forms can edit, as JSON-native values, plus provenance.

    Values are stored natively (a float is a float, not '19.2M'), so a file
    round-trips bit-exactly; the forms' six-digit text is for eyes.  The
    preset name is the constructor the file rebuilds from -- a config is
    "this preset, with these fields", never a free-standing dataclass dump,
    so a file from an older version fails loudly on a field that moved
    instead of silently losing it.
    """
    fields = {}
    for s in enumerate_fields(pll.cfg):
        v = s.value
        fields[s.path] = _jsonable(v) if isinstance(v, tuple) else v
    return {"format": CONFIG_FORMAT, "pllsim": _version(),
            "preset": presets.canonical_name(preset),
            "arch": arch_kind(pll), "fields": fields}


def _jsonable(v):
    """A tuple as JSON lists, pairs kept as pairs (osc.pn_table)."""
    return [_jsonable(x) if isinstance(x, (tuple, list)) else x for x in v]


def _is_pairs(v) -> bool:
    return len(v) > 0 and all(isinstance(x, (tuple, list)) for x in v)


def config_to_json(pll, preset: str) -> str:
    import json
    return json.dumps(config_to_dict(pll, preset), indent=2) + "\n"


def _as_text(v) -> str:
    """A field value as the exact text apply_overrides parses back."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        # an empty tuple must not read as a blank box, which means None
        if _is_pairs(v):          # a table: "f l, f l, ..." (parse_value
            return ", ".join(     # reads it back as the flat run it is)
                " ".join(repr(float(x)) for x in pair) for pair in v)
        return "()" if len(v) == 0 else ", ".join(repr(float(x)) for x in v)
    if isinstance(v, float):
        return repr(v)
    return str(v)


def config_from_dict(d: dict):
    """Rebuild (pll, preset_name) from config_to_dict's output.

    Refuses, with the list, a preset this version does not ship or a field
    the preset's form does not have: both mean the file and the code have
    drifted apart, and a config that loads with fields quietly dropped is
    the "reads correctly and does nothing" defect in file form.
    """
    if not isinstance(d, dict) or d.get("format") != CONFIG_FORMAT:
        raise ValueError(f"not a pllsim config (format {d.get('format') if isinstance(d, dict) else None!r}, "
                         f"expected {CONFIG_FORMAT!r})")
    preset = d.get("preset")
    if not isinstance(preset, str) or preset not in presets.ALL_PRESETS:
        raise ValueError(f"unknown preset {preset!r}; this version ships "
                         f"{', '.join(presets.ALL_PRESETS)}")
    # a file names the preset as it was called when the file was written;
    # the caller gets the name it has now (a form selects by it)
    preset = presets.canonical_name(preset)
    pll = presets.ALL_PRESETS[preset]()
    # 'arch' says what the writer thought the preset was.  A file whose arch
    # and preset disagree was edited by hand or by a tool that got one of
    # them wrong; loading it as whatever the preset says hides which.  (The
    # 'pllsim' key stays provenance only: files from older versions load.)
    if "arch" in d and d["arch"] != arch_kind(pll):
        raise ValueError(f"config says arch {d['arch']!r} but preset {preset!r} "
                         f"is {arch_kind(pll)!r}")
    # unused=True: a file written before the forms hid the fields this
    # architecture never reads still carries them (every ILCM file has an
    # osc.gain).  They load as they always did -- into the config, where
    # nothing reads them -- and the next save leaves them out.
    known = {s.path for s in enumerate_fields(pll.cfg, unused=True)}
    fields = d.get("fields") or {}
    unknown = sorted(set(fields) - known)
    if unknown:
        raise ValueError(f"config carries fields {unknown} that preset "
                         f"{preset!r} has no form field for (written by "
                         f"pllsim {d.get('pllsim')!r}, this is {_version()})")
    apply_overrides(pll.cfg, {k: _as_text(v) for k, v in fields.items()},
                    from_file=True)
    return pll, preset


def config_from_json(text: str):
    import json
    return config_from_dict(json.loads(text))


def _derive_fraction(cfg):
    """Re-derive frac.frac from the frequency plan -- when the plan moved.

    (fout/fref) % 1 is not bit-equal to the literal a preset was written
    with (0.2525 comes back as 0.25249999999999773), so re-deriving on every
    edit made a fractional preset differ from itself after any form round
    trip: frac_offset_hz 9696000.0 -> 9695999.999999912 on an edit to an
    unrelated field (dial audit, INV).  A fraction that already matches the
    plan to 1e-9 is the plan; it is left alone.
    """
    fr = getattr(cfg, "frac", None)
    if fr is not None and hasattr(fr, "frac"):
        derived = (cfg.fout / cfg.fref) % 1.0
        if abs(fr.frac - derived) > 1e-9:
            fr.frac = derived


def _revalidate(cfg):
    """Re-run construction-time validation, children first.

    Safe because every config's ``__post_init__`` is a pure validator: it
    raises or it passes, and never derives state.
    """
    for f in dataclasses.fields(cfg):
        v = getattr(cfg, f.name)
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            _revalidate(v)
    post = getattr(cfg, "__post_init__", None)
    if post is not None:
        post()


def _rebuild_calibrators(cfg):
    from .calibration.lms import SignSignLMS
    for f in dataclasses.fields(cfg):
        v = getattr(cfg, f.name)
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            _rebuild_calibrators(v)
        elif _is_calibrator(v):
            setattr(cfg, f.name, SignSignLMS(
                init=1.0, mu=v.mu,
                gear_shift_n=getattr(v, "gear_shift_n", None),
                mu_final=getattr(v, "mu_final", None)))


def frac_presets() -> list[str]:
    """Preset names with a fractional-N configuration.

    Derived, because four hardcoded copies of this list (two pages in each
    GUI) all still named the same four presets after v0.5.3 added three more
    fractional ones — so half the fractional presets were unreachable from
    the spur and drift pages.
    """
    return [n for n, f in presets.ALL_PRESETS.items()
            if getattr(f().cfg, "frac", None) is not None]


def make_pll(preset_name: str, overrides: dict[str, str] | None = None):
    """Fresh preset instance with optional field overrides applied."""
    pll = presets.ALL_PRESETS[preset_name]()
    if overrides:
        apply_overrides(pll.cfg, overrides)
    return pll


#: Phase of the sine INL the spur pages apply; the pages expose its
#: amplitude and cycle count only.
SPUR_PAGE_INL_PHASE = 0.3


def spur_page_pll(preset_name: str, inl_amp_s: float, inl_cycles: float,
                  gain_residual: float, frac: float | None = None):
    """The loop the spur pages predict and measure: a fractional preset with
    the page's DTC -- its sine INL, its gain error -- and no gain LMS.

    The LMS goes because the page is about what a DTC error *leaves*.  With
    it adapting, both domains take the gain error as removed
    (arch.base.dtc_gain_error) and the page's gain box would move nothing;
    and the prediction this page is validated against (ex15, within 0.2 dB)
    is of the uncalibrated loop.  Before, the three front ends each poked
    ``gain_error_residual`` into a preset that kept its LMS, so the table was
    of one circuit and the "measured" spectrum beside it of another.

    ``frac`` retunes the channel, as the worst-channel sweep does.  Raises
    TypeError for a preset with no DTC.
    """
    pll = make_pll(preset_name)
    c = pll.cfg
    if getattr(c, "frac", None) is None or c.frac.dtc is None:
        raise TypeError(f"{preset_name} is integer-N: no DTC, no fractional spurs")
    if frac is not None:
        c.fout = (int(c.fout / c.fref) + frac) * c.fref
        c.frac.frac = frac
    c.frac.dtc.inl_sin = ((inl_amp_s, inl_cycles, SPUR_PAGE_INL_PHASE)
                          if inl_amp_s else ())
    c.frac.dtc.gain_error_residual = gain_residual
    c.frac.dtc_cal = None
    return pll


def supports_fine(pll) -> bool:
    """Whether this engine records the control node inside a reference period.

    False for both ADPLL modes, and that is the architecture rather than a
    gap: the control word is a digital register that changes once per
    reference edge and holds, so there is no intra-period waveform to sample.
    The analog loops drive a filter with a continuous current, which is
    exactly what makes their ripple -- and their reference spur -- exist.
    """
    return "fine_oversample" in inspect.signature(type(pll).simulate).parameters


def fine_oversample_note(pll, m: int) -> str:
    """What a given M buys and what it costs, or "" if there is nothing to say.

    Two separate traps, and a GUI that offers the knob without saying either
    hands out wrong numbers that look fine.  Below the width of the charge
    pump's reset pulse the sub-interval cannot resolve the doublet that makes
    the reference spur, so the reading comes back optimistic; and the record
    is M floats per reference cycle, which at 150k cycles and M = 512 is
    600 MB of samples before anything is done with them.
    """
    if m <= 1 or not supports_fine(pll):
        return ""
    c = pll.cfg
    sub = 1.0 / (c.fref * m)
    bits = []
    t_reset = getattr(getattr(c, "cp", None), "t_reset", 0.0)
    if t_reset and sub > t_reset:
        bits.append(f"sub-interval {sub * 1e12:.0f} ps is coarser than "
                    f"t_reset {t_reset * 1e12:.0f} ps: the ripple doublet is "
                    f"under-resolved and the spur will read low (M >= "
                    f"{int(np.ceil(1.0 / (c.fref * t_reset)))} resolves it)")
    return "; ".join(bits)


def ref_spur_comparison(pll, m: int = 128, n_cycles: int = 40_000,
                        n_harm: int = 2) -> tuple[list[dict], list[str]]:
    """Analytic vs measured reference spur, as (rows, notes).

    The one comparison neither spur page could make.  Both GUIs had a
    fractional-spur page and no way to see the reference spur at all, because
    it needs an intra-period record and the pages only ever ran the default
    once-per-edge simulate().

    An architecture with no analytic value is not a gap in the table -- the
    sub-sampling loops genuinely have no ripple, since the gm converts the
    held voltage over the same window the loop uses to cancel it, so in lock
    it delivers no charge.  That is why the notes come back with the rows:
    "-" with the reason beside it is the answer, not a missing number.
    """
    if not supports_fine(pll):
        return [], ["this architecture has no analog control node to sample "
                    "inside the reference period"]
    ar = pll.analyze()
    fref = pll.cfg.fref
    kw = simulate_kwargs(pll, noise=False, calibration=False, seed=1,
                         fine_oversample=max(int(m), 2))
    sim = type(pll)(pll.cfg).simulate(n_cycles, **kw)
    analytic = ar.spurs_analytic.get("ref_spur")
    rows = []
    for k in range(1, n_harm + 1):
        meas = sim.spurs_fft.get(round(k * fref, 3))
        rows.append({
            "offset": f"{k * fref / 1e6:.3f} MHz",
            "analytic [dBc]": "-" if (analytic is None or k > 1)
                              else f"{analytic:.1f}",
            "measured [dBc]": "-" if meas is None or meas != meas
                              else f"{meas:.1f}",
        })
    notes = [n for n in ar.notes if "spur" in n.lower() or "ripple" in n.lower()]
    notes += [n for n in sim.notes if "fine" in n.lower() or "spur" in n.lower()]
    hint = fine_oversample_note(pll, m)
    if hint:
        notes.append(hint)
    if analytic is None:
        notes.append("no analytic reference spur for this architecture -- see "
                     "the notes above; a sub-sampling loop delivers no charge "
                     "in lock, so there is no ripple to convert")
    return rows, notes


def fine_record_mb(n_cycles: int, m: int) -> float:
    """Megabytes the fine control-voltage record will occupy."""
    return n_cycles * max(int(m), 1) * 8 / 1e6


def simulate_kwargs(pll, *, noise: bool = True, calibration: bool = True,
                    seed: int = 0, f_start_offset: float = 0.0,
                    dtc_gain_init_error: float = 0.0,
                    fine_oversample: int = 0) -> dict:
    """The simulate() kwargs this architecture actually accepts.

    The engines do not share one signature, and a GUI that assumes they do
    fails at the call: ILCM and MDLL name the starting frequency error
    ``f_free_error``, because their oscillator runs free and the FTL corrects
    it — there is no loop to start off-target — while the other five call the
    same quantity ``f_start_offset``.  Filtering against the real signature
    also keeps a DTC-only knob away from an architecture that has no DTC.
    """
    params = inspect.signature(type(pll).simulate).parameters
    kw: dict[str, Any] = dict(noise=noise, calibration=calibration,
                              seed=seed)
    start = start_offset_kwarg(pll)
    if start is not None:
        kw[start] = f_start_offset
    # 0 means "leave the engine's own start", as for fine_oversample below:
    # that start is 0 under an adapting gain LMS and the configured
    # frac.dtc.gain_error_residual without one (arch.base.dtc_gain_error), and
    # an explicit 0.0 here would put the form's "no error" over the config's
    if dtc_gain_init_error and "dtc_gain_init_error" in params and (
            getattr(pll.cfg, "frac", None) is not None
            or getattr(pll.cfg, "mode", "") == "dtc_bbpd"):
        kw["dtc_gain_init_error"] = dtc_gain_init_error
    # 0 means "leave the engine's own default", which is not the same as 1:
    # ILCM and MDLL default to 4 because their jitter figure is defined inside
    # the period, and forcing 1 would silently redefine what they report
    if fine_oversample > 0 and "fine_oversample" in params:
        kw["fine_oversample"] = int(fine_oversample)
    return kw


def osc_bank_report(cfg) -> list[tuple[str, str, str]]:
    """Coarse-band-bank sizing rows: (metric, zh note, value) for the forms.

    Empty when the oscillator has no control-voltage range, because without one
    every band reaches every frequency and there is nothing to report.  With a
    range the two questions worth answering before a run are whether the bank
    covers the target at all and whether adjacent bands join up — a gap reads
    as a loop that will not lock rather than as a mis-sized oscillator.
    """
    osc = getattr(cfg, "osc", None)
    if osc is None or not getattr(osc, "v_limited", False):
        return []
    lo, hi = osc.bank_range_hz()
    rows = [("bank range", "频段总覆盖",
             f"{lo / 1e9:.3f}-{hi / 1e9:.3f} GHz")]
    b_lo, b_hi = osc.band_range_hz(0)
    rows.append(("band span", "单频段跨度",
                 f"{(b_hi - b_lo) / 1e6:.1f} MHz"))
    if osc.n_bands > 1:
        ov = osc.band_overlap_hz()
        rows.append(("band overlap", "相邻频段重叠",
                     f"{ov / 1e6:+.1f} MHz"
                     + ("" if ov > 0 else "  (GAP — bank not continuous)")))
    covers = lo <= cfg.fout <= hi
    rows.append(("fout reachable", "目标频率可达",
                 "yes" if covers else "NO — target outside the bank"))
    return rows


def arch_kind(pll) -> str:
    return type(pll).__name__


_SI_BY_EXP = {e: p for p, e in _SI.items() if p not in ("K", "\u00b5", "\u03bc")}


def fmt_number(v: float) -> str:
    """Engineering notation for a text input: 19.2M, 680p, 100k.

    Values between 1e-3 and 1e3 stay plain (0.15, 2, 15.625), because a
    ratio written as 150m reads wrong to everyone; outside that band the SI
    prefix replaces the exponent.  Six significant digits, like before.
    Beyond yocto/exa the exponent form comes back rather than a wrong prefix.
    """
    if v == 0 or not math.isfinite(v):
        return f"{v:g}"
    a = abs(v)
    if 1e-3 <= a < 1e3:
        return f"{v:.6g}"
    exp3 = int(math.floor(math.log10(a)) // 3) * 3
    if exp3 not in _SI_BY_EXP:
        return f"{v:.6g}"
    mant = float(f"{v / 10.0 ** exp3:.6g}")
    if abs(mant) >= 1000.0:            # 999.9996 rounded up a decade
        exp3 += 3
        if exp3 not in _SI_BY_EXP:
            return f"{v:.6g}"
        mant = float(f"{v / 10.0 ** exp3:.6g}")
    return f"{mant:.6g}{_SI_BY_EXP[exp3]}"


def fmt_value(v) -> str:
    """Format a field value for a text input (engineering notation)."""
    if v is None:
        return ""
    if isinstance(v, bool):        # before int: bool is an int subclass
        return "true" if v else "false"
    if isinstance(v, float):
        return fmt_number(v)
    if isinstance(v, tuple):
        # "()" rather than "": a blank box means None, and an empty INL
        # polynomial is a value, not an absence
        if _is_pairs(v):
            return ", ".join(" ".join(fmt_number(float(x)) for x in pair)
                             for pair in v)
        return "()" if len(v) == 0 else ", ".join(fmt_number(float(x)) for x in v)
    return str(v)


def mc_build_frac_cppll(rng, s_mismatch: float = 1.5, s_leak: float = 2e-9,
                        s_gain: float = 0.05, s_inl: float = 0.7e-12,
                        s_kvco: float = 3e6, n_cycles: int = 150_000):
    """Module-level MC build (picklable for ProcessPoolExecutor) — the ex11
    fractional-N CPPLL with per-chip draws; sigmas adjustable from the GUI."""
    import numpy as np

    from .arch.cppll import CPPLL, CPPLLConfig, FracConfig
    from .blocks.chargepump import CPConfig
    from .blocks.dtc import DTCConfig
    from .blocks.loopfilter import FilterDesign
    from .blocks.oscillator import OscConfig
    from .calibration.lms import SignSignLMS

    mismatch = rng.normal(0.0, s_mismatch)
    leakage = abs(rng.normal(0.0, s_leak))
    dtc_gain_err = rng.normal(0.0, s_gain)
    inl_amp = abs(rng.normal(0.0, s_inl))
    inl_phase = rng.uniform(0, 2 * np.pi)
    kvco = rng.normal(60e6, s_kvco)
    f1f3 = max(rng.normal(3e5, 6e4), 5e4)
    frac = 0.2525
    cfg = CPPLLConfig(
        fref=38.4e6, fout=(156 + frac) * 38.4e6,
        osc=OscConfig(f0=5.95e9, gain=kvco, pn_dbchz=-120.0, pn_foffset=1e6,
                      pn_f1f3=f1f3, pn_floor_dbchz=-152.0),
        cp=CPConfig(icp=1.5e-3, mismatch_pct=mismatch, leakage_a=leakage,
                    t_reset=150e-12),
        filt=FilterDesign(c1=470e-12, r2=15e3, c2=3.3e-12, r3=1.5e3,
                          c3=2.2e-12),
        ref_pn_dbchz=-160.0,
        frac=FracConfig(
            frac=frac, mash_order=2,
            dtc=DTCConfig(t_res=250e-15, n_bits=12, jitter_rms_s=30e-15,
                          inl_sin=(inl_amp, 3.0, inl_phase)),
            dtc_cal=SignSignLMS(init=1.0, mu=5e-6, gear_shift_n=60_000,
                                mu_final=5e-7)))
    sim_kwargs = dict(n_cycles=n_cycles, dtc_gain_init_error=dtc_gain_err)
    params = dict(mismatch_pct=mismatch, leakage_na=leakage * 1e9,
                  dtc_gain_err=dtc_gain_err, inl_amp_ps=inl_amp * 1e12,
                  kvco_mhz=kvco / 1e6)
    return CPPLL(cfg), sim_kwargs, params
