"""全ページ共通の見た目調整（軽量なCSS注入）。"""
from __future__ import annotations

import streamlit as st

_CSS = """
<style>
[data-testid="stAppViewContainer"] { background-color: #f4f6fb; }

/* 全体を縦方向にコンパクトに（上部タブとの被りを避けるため上だけ少し多め） */
.block-container { padding-top: 3rem !important; padding-bottom: 1.5rem !important; }
h1 { font-size: 1.4rem !important; margin: 0 0 0.1rem 0 !important; }
h3 { font-size: 1rem !important; margin: 0 0 0.1rem 0 !important; }
p, .stCaption, [data-testid="stCaptionContainer"] { margin-bottom: 0.15rem !important; }
hr { margin: 0.5rem 0 !important; }
div[data-testid="stVerticalBlock"] { gap: 0.4rem !important; }

[data-testid="stVerticalBlockBorderWrapper"] {
    background: #ffffff;
    border-radius: 14px !important;
    box-shadow: 0 2px 10px rgba(30, 60, 120, 0.06);
    padding: 0.3rem 0.4rem !important;
}

/* st.metricを小さく */
div[data-testid="stMetric"] { padding: 0.1rem 0 !important; }
div[data-testid="stMetricValue"] { font-size: 1.05rem !important; }
div[data-testid="stMetricLabel"] { font-size: 0.7rem !important; }

.dtb-big { font-size: 1.6rem; font-weight: 700; color: #1e3a8a; line-height: 1.15; text-align: right; }
.dtb-big.negative { color: #b91c1c; }
.dtb-big.dtb-inline { font-size: 1.15rem; }
.dtb-sub { color: #64748b; font-size: 0.8rem; text-align: right; }
.dtb-badge {
    display: inline-block; padding: 0.1rem 0.6rem; border-radius: 999px;
    font-size: 0.75rem; font-weight: 600; background: #eef2ff; color: #3730a3;
}
.dtb-row { font-size: 0.9rem; margin: 0.1rem 0; }
.dtb-stats { display: flex; gap: 0.9rem; font-size: 0.8rem; color: #33415c; justify-content: flex-end; }
.dtb-stats b { color: #1e3a8a; }

/* 見出し＋損益／バッジを、画面幅に関わらず常に横並びにする（st.columnsはモバイルで縦積みになるため使わない） */
.dtb-headrow { display: flex; justify-content: space-between; align-items: baseline; gap: 0.5rem; flex-wrap: nowrap; }
.dtb-headrow h1, .dtb-headrow h3 { margin: 0 !important; white-space: nowrap; }
.dtb-headrow .dtb-big, .dtb-headrow .dtb-sub { text-align: right; }
.dtb-headrow-right { display: flex; align-items: baseline; gap: 0.4rem; flex-shrink: 0; }

/* 月ごとの内訳（取引件数・勝率）を小さく横並びで表示 */
.dtb-month-stats { display: flex; gap: 0.7rem; font-size: 0.68rem; color: #64748b; justify-content: space-around; flex-wrap: wrap; margin-top: 0.2rem; }
.dtb-month-stats .m { text-align: center; }
.dtb-month-stats .m b { color: #1e3a8a; display: block; font-size: 0.7rem; }
</style>
"""


def inject() -> None:
    st.markdown(_CSS, unsafe_allow_html=True)
