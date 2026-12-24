"""Measured phase-noise import: Leeson fit, closed-loop fit, attribution."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import io

import matplotlib.pyplot as plt
import streamlit as st
from _common import L, show_fig, sidebar_lang_toggle

st.set_page_config(page_title="Fit", layout="wide")
sidebar_lang_toggle()

import numpy as np

from pllsim import presets
from pllsim.core.jitter import ldbc_from_sphi
from pllsim.fit import (
    LEESON_CAVEAT,
    attribute_budget,
    fit_closed_loop,
    fit_leeson,
    load_pn_csv,
    parse_window,
)

st.title(L("实测相噪导入与拟合", "Measured phase-noise fitting"))
up = st.file_uploader(L("上传 (offset_hz, dBc/Hz) CSV（E5052/FSWP 导出均可）",
                        "upload an (offset_hz, dBc/Hz) CSV"), type=None)
demo = st.checkbox(L("没有数据？用合成示例（Wu'19 类 SPLL + 0.5 dB 仪器噪声）",
                     "no data? use a synthetic example"), value=up is None)

f = l = None
if up is not None:
    f, l = load_pn_csv(io.StringIO(up.getvalue().decode(errors="ignore")))
elif demo:
    pll = presets.spll_frac_52m_6p253g()
    ar = pll.analyze()
    sel = (ar.f >= 3e3) & (ar.f <= 40e6)
    rng = np.random.default_rng(42)
    f = ar.f[sel]
    l = ldbc_from_sphi(ar.pn_breakdown["total"][sel]) \
        + rng.normal(0, 0.5, int(sel.sum()))

if f is not None and l is not None:
    st.caption(f"{f.size} points, {f[0]:.3g} Hz - {f[-1]:.3g} Hz")
    mode = st.radio(L("拟合模式", "fit mode"),
                    [L("自由振荡 (Leeson)", "free-running (Leeson)"),
                     L("闭环频谱", "locked spectrum"),
                     L("预算归因", "budget attribution")], horizontal=True)
    wl, wh = st.columns(2)
    w_lo = wl.text_input(L("Leeson 拟合窗口下限 f_min [Hz]（留空 = 不限）",
                           "Leeson fit window f_min [Hz] (empty = no limit)"),
                         key="fit_f_min")
    w_hi = wh.text_input(L("Leeson 拟合窗口上限 f_max [Hz]（留空 = 不限）",
                           "Leeson fit window f_max [Hz] (empty = no limit)"),
                         key="fit_f_max")
    if st.button("Fit", type="primary"):
        fig, ax = plt.subplots(figsize=(8, 4.5))
        ax.semilogx(f, l, ".", ms=3, alpha=0.5, label="data")
        if mode.startswith(("自由", "free")):
            try:
                lo, hi = parse_window(w_lo, w_hi)
                lee = fit_leeson(f, l, f_min=lo, f_max=hi)
            except ValueError as e:
                # a window that cannot be fitted: said where the result
                # would have been, not as a traceback
                plt.close(fig)
                st.error(str(e))
                st.stop()
            st.json({"L(1MHz) 1/f^2": f"{lee.pn_dbchz:.1f} dBc/Hz",
                     "1/f^3 corner": f"{lee.pn_f1f3 / 1e3:.0f} kHz",
                     "floor": f"{lee.pn_floor_dbchz:.1f} dBc/Hz",
                     "residual": f"{lee.residual_db_rms:.2f} dB rms",
                     **dict(lee.deviation_rows())})
            # what the fit found about its own data (issue #107), then what
            # every such fit carries
            for note in lee.notes:
                st.warning(note)
            st.caption(L(*LEESON_CAVEAT))
            lee.draw(ax, f)
        elif mode.startswith(("闭环", "locked")):
            cl = fit_closed_loop(f, l)
            st.json({"in-band": f"{cl.inband_dbchz:.1f} dBc/Hz",
                     "f_3db": f"{cl.f_3db / 1e3:.0f} kHz",
                     "UGB est": f"{cl.f_ugb / 1e3:.0f} kHz",
                     "peaking": f"{cl.peaking_db:.1f} dB",
                     "skirt L(1M) AS SEEN": f"{cl.osc.pn_dbchz:.1f} dBc/Hz",
                     "residual": f"{cl.residual_db_rms:.2f} dB rms"})
            # what the estimators did not find (issue #98): a number with
            # nothing beside it reads as a measurement
            for note in cl.notes:
                st.warning(note)
            st.caption(L("裙边三元组只是 VCO 上界；总噪声图上读不出 PM——"
                         "这是单条曲线的物理极限（ex16）。",
                         "the skirt triple only upper-bounds the VCO and PM "
                         "is not readable from a total-noise plot — limits "
                         "of one curve (ex16)."))
        else:
            nm = st.session_state.get("att_preset", "spll_frac_52m_6p253g")
            att = attribute_budget(presets.ALL_PRESETS[nm](), f, l)
            st.write(L("按形状可辨识组的 NNLS 因子（1.0 = 在预算内）：",
                       "NNLS factors per shape-identifiable group:"))
            st.dataframe([{"group": "+".join(g),
                           "factor": round(att.factors[g], 2),
                           "dB": round(att.factors_db[g], 1)}
                          for g in att.groups], use_container_width=True)
            st.info("; ".join(att.notes)
                    + f"  (residual {att.residual_db_rms:.2f} dB rms)")
        ax.set_xlabel("offset [Hz]")
        ax.set_ylabel("L(f) [dBc/Hz]")
        ax.legend()
        ax.grid(alpha=0.3, which="both")
        show_fig(fig)
    st.selectbox(L("归因用的预算基准 preset", "budget baseline preset"),
                 list(presets.ALL_PRESETS), key="att_preset",
                 index=list(presets.ALL_PRESETS).index(
                     "spll_frac_52m_6p253g"))
