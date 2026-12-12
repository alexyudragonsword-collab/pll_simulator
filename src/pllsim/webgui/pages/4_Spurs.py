"""Deterministic fractional-spur prediction (DTC quant + INL + gain)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib.pyplot as plt
import numpy as np
import streamlit as st
from _common import L, show_fig, sidebar_lang_toggle

st.set_page_config(page_title="Spurs", layout="wide")
sidebar_lang_toggle()

from pllsim.guiutil import (
    fine_oversample_note,
    fine_record_mb,
    frac_presets,
    make_pll,
    ref_spur_comparison,
    simulate_kwargs,
    spur_page_pll,
    supports_fine,
)
from pllsim.plotting import plot_spur_spectrum

FRAC_PRESETS = frac_presets()

st.title(L("DTC 小数杂散预测", "DTC fractional-spur prediction"))
preset = st.selectbox("preset", FRAC_PRESETS)
# no "k max" box: it was read and passed to nothing for four releases --
# exactly this repo's decorative-parameter bug, in the GUI layer.  The
# analytic table always carries the model's kmax=6 harmonics.
c = st.columns(3)
inl_amp = float(c[0].text_input(L("正弦 INL 幅度 [s]", "sine INL amp [s]"),
                                "50e-15"))
inl_cyc = float(c[1].text_input(L("INL 周期数", "INL cycles"), "1.0"))
gain_eps = float(c[2].text_input(L("DTC 增益误差", "DTC gain error"), "0.002"))
st.caption(L("本页关掉增益 LMS：填入的增益误差就是 DTC 留下的误差，下面的预测表和实测谱"
             "是同一个电路。（配置里有 LMS 在自适应时，analyze 和 simulate 都当它已被"
             "校掉。）",
             "this page runs without the gain LMS: the gain error typed here is "
             "what the DTC keeps, and the table and the measured spectrum below "
             "are of that one circuit.  (With an LMS adapting, analyze and "
             "simulate both take the error as removed.)"))

if st.button(L("预测（经 analyze 的环路 NTF）",
               "Predict (through the loop NTF)"), type="primary",
             key="predict"):
    pll = spur_page_pll(preset, inl_amp, inl_cyc, gain_eps)
    with st.spinner("analyze..."):
        ar = pll.analyze()
    st.session_state["spur_tab"] = {
        k: float(v) for k, v in ar.spurs_analytic.items()
        if k.startswith("frac_spur")}

tab: dict | None = st.session_state.get("spur_tab")
if tab:
    rows = [{"offset": k.split("@")[1], "spur [dBc]": round(v, 1)}
            for k, v in sorted(tab.items(), key=lambda kv: -kv[1])]
    st.dataframe(rows, use_container_width=True)
    st.caption(L("预测与无噪声时域在 0.2 dB 内吻合（ex15 验证）；实测读数在音强"
                 "低于本底后受噪底限制。",
                 "matches the noise-free time domain within 0.2 dB (ex15); "
                 "measured readings floor at the local noise."))

st.subheader(L("时域实测谱（与上表对照）",
               "Measured spectrum (against the table above)"))
st.caption(L("解析表是预测，这里是同一配置跑出来的周期图，杂散位置已标注 —— "
             "ex15 的对照就是这两者。",
             "the table is the prediction; this is the periodogram of the same "
             "config with the detected spurs marked — ex15 compares the two."))
cm = st.columns(2)
n_meas = int(cm[0].number_input(L("参考周期数", "ref cycles"), 50_000, 500_000,
                                150_000, 50_000))
# M belongs here too, not only in the reference-spur section below: without
# an intra-period record this spectrum can show fractional spurs and nothing
# else, so the reference spur the page discusses is simply absent from it.
m_meas = int(cm[1].number_input(
    L("周期内细采样 M（0=引擎默认）", "intra-period samples M (0 = default)"),
    0, 4096, 0, 16, key="m_meas",
    help=L("大于 1 才能在这张谱里看到参考杂散；对无周期内记录的架构（ADPLL）会"
           "被忽略。", "M > 1 is what puts the reference spur in this "
           "spectrum; ignored for architectures with no intra-period record "
           "(ADPLL).")))
if st.button(L("仿真并画谱", "Simulate and plot"), key="measure"):
    pll = spur_page_pll(preset, inl_amp, inl_cyc, gain_eps)
    if m_meas > 1 and not supports_fine(pll):
        st.info(L("该架构没有周期内记录，M 已忽略。",
                  "this architecture has no intra-period record; M ignored."))
    with st.spinner(L("时域仿真中…", "simulating...")):
        # through simulate_kwargs, which filters by the engine's signature:
        # two of the fractional presets in this page's dropdown are ADPLLs
        # and take no fine_oversample at all
        sim = pll.simulate(n_meas, **simulate_kwargs(
            pll, seed=2, fine_oversample=m_meas))
    for note in sim.notes:
        st.warning(note)
    show_fig(plot_spur_spectrum(
        sim, ar=spur_page_pll(preset, inl_amp, inl_cyc, gain_eps).analyze()))

st.subheader(L("参考杂散：解析 vs 时域", "Reference spur: analytic vs time domain"))
st.caption(L("这页原来只能看小数杂散。参考杂散整个活在一个参考周期内，每个参考沿"
             "取一个点看不到它 —— 必须用周期内细采样。",
             "this page could only ever show fractional spurs.  The reference "
             "spur lives entirely inside one reference period, so one sample "
             "per reference edge sees none of it — it needs intra-period "
             "sampling."))
cr = st.columns([1, 1, 3])
m_os = int(cr[0].number_input("M", 2, 4096, 128, 32))
n_ref_cyc = int(cr[1].number_input(L("周期数", "cycles"), 5_000, 200_000,
                                   40_000, 5_000))
_p = make_pll(preset)
_hint = fine_oversample_note(_p, m_os)
cr[2].caption(f"record ~{fine_record_mb(n_ref_cyc, m_os):.0f} MB"
              + (f" — {_hint}" if _hint else ""))
if st.button(L("比较参考杂散", "Compare the reference spur"),
             key="ref_spur"):
    pll = make_pll(preset)
    with st.spinner(L("时域仿真中…", "simulating...")):
        rows, notes = ref_spur_comparison(pll, m=m_os, n_cycles=n_ref_cyc)
    if rows:
        st.dataframe(rows, use_container_width=True)
    for n in notes:
        st.info(n)

st.subheader(L("最差通道扫描", "Worst-channel sweep"))
if st.button("Sweep channels", key="sweep"):
    pll0 = make_pll(preset)      # the preset picked above, not a fixed one
    fracs = [0.0013, 0.0053, 0.0161, 0.0503, 0.1253, 0.2503, 0.3753, 0.4703]
    worst = []
    with st.spinner("sweeping..."):
        for fr in fracs:
            pll = spur_page_pll(preset, inl_amp, inl_cyc, gain_eps, frac=fr)
            ar = pll.analyze()
            t = [v for k, v in ar.spurs_analytic.items()
                 if k.startswith("frac_spur")]
            worst.append(max(t) if t else np.nan)
    fig, ax = plt.subplots(figsize=(7, 4))
    beats = [f * pll0.cfg.fref for f in fracs]
    ax.semilogx(beats, worst, "o-")
    ax.axvline(pll0.analyze().loop.f_ugb, color="gray", ls=":", label="UGB")
    ax.set_xlabel("fractional beat frac*fref [Hz]")
    ax.set_ylabel("worst spur [dBc]")
    ax.legend()
    ax.grid(alpha=0.3, which="both")
    ax.set_title(f"{preset}: worst fractional spur vs channel")
    show_fig(fig)
    # naming the preset on the result, not just in the selector above: the
    # sweep used to scan a fixed preset regardless of the selection, and a
    # chart that does not say what it swept cannot show that it was wrong
    st.caption(L(f"扫描对象：{preset}。近整数通道最差：差拍落在环路带宽内，"
                 "|NTF| ~ 1。",
                 f"swept: {preset}. Near-integer channels are worst: the "
                 "beat lands inside the loop BW where |NTF| ~ 1."))
