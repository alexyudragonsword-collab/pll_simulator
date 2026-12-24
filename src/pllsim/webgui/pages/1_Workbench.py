"""Architecture workbench: preset -> edit every parameter -> analyze/simulate."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import streamlit as st
from _common import (
    L,
    changed_only,
    config_form,
    metric_row,
    show_fig,
    sidebar_lang_toggle,
)

st.set_page_config(page_title="Workbench", layout="wide")
sidebar_lang_toggle()

from pllsim import presets
from pllsim.guiutil import (
    fine_oversample_note,
    fine_record_mb,
    make_pll,
    osc_bank_report,
    simulate_kwargs,
    supports_fine,
)
from pllsim.plotting import plot_ipn_pie, plot_pn_breakdown

st.title(L("架构工作台", "Architecture workbench"))

names = list(presets.ALL_PRESETS)
handoff = st.session_state.get("wb_handoff")
if handoff is not None:
    label = st.session_state.get("wb_handoff_label", "selector")
    c1, c2 = st.columns([4, 1])
    c1.info(L(f"正在编辑来自选型器的候选：{label}（不是 preset）",
              f"editing a candidate handed over by the selector: {label} "
              "(not a preset)"))
    if c2.button(L("回到 preset", "back to presets")):
        st.session_state.pop("wb_handoff", None)
        st.session_state.pop("wb_handoff_preset", None)
        st.rerun()

default = st.session_state.get("workbench_preset", names[0])
preset = st.selectbox(L("preset（每次运行取全新实例）",
                        "preset (fresh instance per run)"), names,
                      index=names.index(default) if default in names else 0,
                      disabled=handoff is not None)
st.session_state["workbench_preset"] = preset

base = handoff if handoff is not None else presets.ALL_PRESETS[preset]()


def build(overrides):
    """A PLL for the current selection, whether preset or handed over."""
    if handoff is None:
        return make_pll(preset, overrides)
    from pllsim.guiutil import apply_overrides
    apply_overrides(handoff.cfg, overrides)
    return handoff
st.caption(f"{type(base).__name__}: "
           f"fref = {base.cfg.fref / 1e6:g} MHz -> "
           f"fout = {base.cfg.fout / 1e9:.6g} GHz")

# filled in after the form runs, but rendered here — a bank that cannot reach
# the target is the first thing to know, not a footnote under 30 text boxes
bank_slot = st.container()

overrides_all = config_form(base.cfg, key_prefix=preset)
overrides = changed_only(presets.ALL_PRESETS[preset]().cfg, overrides_all)
if overrides:
    st.info(L("已修改: ", "edited: ") + ", ".join(overrides))

# coarse-band sizing, shown only once the varactor has a range: with an
# unlimited control voltage one band reaches everything and the bank is inert
form_error = None
try:
    bank = osc_bank_report(build(overrides).cfg)
except Exception as e:
    # a value the form cannot use.  This used to be left for "the run" to
    # report, and the run never got the chance: the simulate column built
    # the model on its way to drawing its options and the page ended in a
    # traceback -- for one mistyped digit, and now for a phase-noise table
    # with an odd number in it.  Said once, here, and nothing below runs.
    form_error = e
    bank = []
    st.error(f"{type(e).__name__}: {e}")
if bank:
    with bank_slot:
        st.markdown("**" + L("粗调频段组 (osc.v_min / v_max)",
                             "Coarse band bank (osc.v_min / v_max)") + "**")
        metric_row([(L(zh, en), val) for en, zh, val in bank])

# ---------------------------------------------------------- config file
# an edit used to vanish with the process; the file is the preset name plus
# the edited fields, bit-exact, and loads back through the same handoff path
# the selector uses
with st.expander(L("配置文件（JSON：保存 / 载入这套参数）",
                   "Config file (JSON: save / load this parameter set)")):
    from pllsim.guiutil import config_from_json, config_to_json
    src_preset = (st.session_state.get("wb_handoff_preset")
                  if handoff is not None else preset)
    cc1, cc2 = st.columns(2)
    if src_preset is None:
        cc1.caption(L("选型器候选没有 preset 来源，无法写成配置文件",
                      "a selector candidate has no preset to rebuild from; "
                      "it cannot be written as a config file"))
    else:
        try:
            cc1.download_button(
                L("下载当前配置", "Download current config"),
                data=config_to_json(build(dict(overrides)), src_preset),
                file_name=f"{src_preset}.pllsim.json", mime="application/json")
        except Exception as e:                 # a half-typed override
            cc1.error(f"{type(e).__name__}: {e}")
    up = cc2.file_uploader(L("载入配置文件", "Load a config file"),
                           type=["json"], key="wb_cfg_upload")
    if up is not None:
        token = f"{up.name}:{up.size}"
        if st.session_state.get("wb_cfg_loaded") != token:
            try:
                loaded, name = config_from_json(up.getvalue().decode("utf-8"))
            except Exception as e:
                st.error(f"{type(e).__name__}: {e}")
            else:
                st.session_state["wb_cfg_loaded"] = token
                st.session_state["wb_handoff"] = loaded
                st.session_state["wb_handoff_preset"] = name
                st.session_state["wb_handoff_label"] = f"{up.name} ({name})"
                st.session_state.pop("wb_ar", None)
                st.session_state.pop("wb_sim", None)
                st.rerun()

col_a, col_s = st.columns(2)

# ------------------------------------------------------------- analyze
with col_a:
    st.subheader("analyze() — " + L("线性模型", "linear model"))
    if st.button("Run analyze", type="primary", disabled=form_error is not None):
        with st.spinner("analyze..."):
            pll = build(overrides)
            st.session_state["wb_ar"] = pll.analyze()
    ar = st.session_state.get("wb_ar")
    if ar is not None:
        metric_row([
            ("jitter", f"{ar.jitter_fs:.1f} fs"),
            ("IPN", f"{ar.ipn_dbc:.1f} dBc"),
            ("UGB", f"{ar.loop.f_ugb / 1e3:.0f} kHz"
             if np.isfinite(ar.loop.f_ugb) else "-"),
            ("PM", f"{ar.loop.pm_deg:.0f} deg"
             if np.isfinite(ar.loop.pm_deg) else "-"),
        ])
        show_fig(plot_pn_breakdown(ar, None))
        # the curve says what shape the noise is; the pie says what to fix
        show_fig(plot_ipn_pie(ar))
        st.dataframe([{"source": k, "share [%]": round(share * 100, 1),
                       "jitter [fs]": round(j, 1)}
                      for k, share, j in ar.ipn_shares()],
                     use_container_width=True)
        if ar.spurs_analytic:
            st.write(L("解析杂散 [dBc]:", "analytic spurs [dBc]:"))
            st.json({k: round(float(v), 1)
                     for k, v in ar.spurs_analytic.items()})
        for n in ar.notes:
            st.caption("note: " + n)

# ------------------------------------------------------------ simulate
with col_s:
    st.subheader("simulate() — " + L("时域行为级", "time-domain behavioral"))
    c1, c2, c3 = st.columns(3)
    n_cycles = int(c1.number_input(L("参考周期数", "ref cycles"),
                                   10_000, 2_000_000, 150_000, 10_000))
    seed = int(c2.number_input("seed", 0, 9999, 1))
    f_off = float(c3.number_input(L("起始频偏 [MHz]", "start offset [MHz]"),
                                  -500.0, 500.0, 0.0)) * 1e6
    c4, c5, c6 = st.columns(3)
    noise = c4.checkbox(L("噪声", "noise"), True)
    cal = c5.checkbox(L("校准", "calibration"), True)
    dtc_err = float(c6.number_input(L("DTC 增益误差", "DTC gain error"),
                                    -0.5, 0.5, 0.0, 0.01))
    m_os = 0
    if form_error is None and supports_fine(build(overrides)):
        m_os = int(st.number_input(
            L("参考周期内细采样 M（0=引擎默认）",
              "intra-period samples M (0 = engine default)"),
            0, 4096, 0, 16,
            help=L("大于 1 才能看到参考杂散：控制节点的纹波整个活在一个参考周期"
                   "内，每周期取一个点看不到它。代价是记录量与运行时间都乘 M。",
                   "M > 1 is what makes the reference spur visible: the ripple "
                   "lives entirely inside one reference period, so one sample "
                   "per edge sees none of it.  Record size and runtime both "
                   "scale with M.")))
        if m_os > 1:
            note = fine_oversample_note(build(overrides), m_os)
            mb = fine_record_mb(n_cycles, m_os)
            st.caption(f"record ~{mb:.0f} MB" + (f" — {note}" if note else ""))
            if mb > 500:
                st.warning(L(f"细采样记录约 {mb:.0f} MB，先降周期数或 M。",
                             f"the fine record is ~{mb:.0f} MB; lower the "
                             "cycle count or M first."))
    if st.button("Run simulate", type="primary", disabled=form_error is not None):
        with st.spinner(L("时域仿真中…", "simulating...")):
            pll = build(overrides)
            kw = simulate_kwargs(pll, noise=noise, calibration=cal, seed=seed,
                                 f_start_offset=f_off,
                                 dtc_gain_init_error=dtc_err,
                                 fine_oversample=m_os)
            st.session_state["wb_sim"] = pll.simulate(n_cycles, **kw)
            st.session_state["wb_ar_overlay"] = make_pll(
                preset, overrides).analyze()
    sim = st.session_state.get("wb_sim")
    if sim is not None:
        metric_row([
            ("jitter", f"{sim.jitter_fs:.1f} fs" if sim.jitter_fs else "-"),
            ("lock", f"{sim.lock_time_s * 1e6:.1f} us"
             if sim.lock_time_s is not None else "-"),
            ("f_end", f"{sim.freq_out[-1] / 1e9:.6f} GHz"),
        ])
        for note in sim.notes:      # e.g. "still settling" — the jitter above
            st.warning(note)        # then includes a calibration transient
        show_fig(plot_pn_breakdown(st.session_state["wb_ar_overlay"], sim))
        import matplotlib.pyplot as plt
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(8, 5), sharex=True)
        a1.plot(sim.t * 1e6, (sim.freq_out - sim.f0) / 1e6, lw=0.7)
        a1.set_ylabel("f err [MHz]")
        a1.grid(alpha=0.3)
        a2.plot(sim.t * 1e6, sim.ctrl, lw=0.7, color="C1")
        a2.set_ylabel("vctrl / OTW")
        a2.set_xlabel("t [us]")
        a2.grid(alpha=0.3)
        show_fig(fig)
        for k, tr in sim.cal_traces.items():
            fig, ax = plt.subplots(figsize=(8, 2.2))
            ax.plot(sim.t * 1e6, tr, lw=0.8)
            ax.set_ylabel(k)
            ax.set_xlabel("t [us]")
            ax.grid(alpha=0.3)
            show_fig(fig)
        if sim.spurs_fft:
            st.write(L("FFT 提取杂散 [dBc]:", "FFT-extracted spurs [dBc]:"))
            st.json({f"{f / 1e3:.1f} kHz": (round(float(v), 1)
                     if np.isfinite(v) else "below noise")
                     for f, v in sim.spurs_fft.items()})
