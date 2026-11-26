"""ホーム画面（ダッシュボード）。今日・今月・今年の成績を表示する。

pnl_jpy が記録された行（＝決済済みの実トレード）だけを実績として集計する。
まだ実トレードが無い間は「実績がありません」の空表示になる（Stage Cの売り側実装後に数字が入る）。
スマホで「Todayが1取引なら1画面に収まる」ことを意識して、縦方向にコンパクトなレイアウトにしている。

見出し行（タイトル／TODAY・MONTH・YEAR）は st.columns ではなく1つのHTMLブロック（flexbox）で
組んでいる。st.columns はブラウザ幅が狭いと縦積みに変わってしまい、スマホで「見出しと金額が
同じ行に並ばない」問題が起きるため（2026-09-20判明・対応）。
"""
from __future__ import annotations

import calendar
from datetime import date

import altair as alt
import pandas as pd
import streamlit as st
import yfinance as yf

from common import analytics, db
from common.style import inject

inject()

WEEKDAY_JP = "月火水木金土日"

today = date.today()
settings = db.get_settings()
mode_label = {"log_only": "🟡 ログのみ", "paper": "🔵 検証用API", "live": "🔴 本番"}

st.markdown(
    f'<div class="dtb-headrow">'
    f'<h1>📈 Trading Dashboard</h1>'
    f'<div class="dtb-headrow-right"><span class="dtb-badge">'
    f'{mode_label.get(settings.get("mode"), "?")}</span></div>'
    f'</div>',
    unsafe_allow_html=True,
)

st.markdown('<div style="height:1.8rem"></div>', unsafe_allow_html=True)


def _pnl_inline_html(pnl: float, pct: float | None) -> str:
    """見出し行の右側に、損益金額（やや小さめ）とその下に%を表示する。"""
    cls = "" if pnl >= 0 else "negative"
    pct_text = f"{pct:+.2f}%" if pct is not None else ""
    return (
        f'<div class="dtb-headrow-right">'
        f'<div class="dtb-big dtb-inline {cls}">{pnl:+,.0f}円</div>'
        f'<div class="dtb-sub">{pct_text}</div>'
        f'</div>'
    )


def _stats_html(summary: analytics.Summary) -> str:
    win_rate = f"{summary.win_rate_pct:.0f}%" if summary.win_rate_pct is not None else "—"
    return (
        f'<div class="dtb-stats">取引件数 <b>{summary.trade_count}</b>'
        f'・勝率 <b>{win_rate}</b></div>'
    )


def _current_price(ticker: str) -> float | None:
    """yfinanceで現在値（参考値。15〜20分程度遅延の可能性）を取得する。取れなければNone。"""
    try:
        price = yf.Ticker(f"{ticker}.T").fast_info.last_price
        return float(price) if price else None
    except Exception:  # noqa: BLE001
        return None


def _open_position_row_html(t: dict) -> str:
    """保有中（決済前）の建玉を1行ぶんのHTMLにする。含み損益はyfinanceの参考値で計算する。"""
    ticker = t.get("ticker", "")
    name = t.get("name", "") or ""
    entry_price = t.get("price")
    shares = t.get("shares")
    current_price = _current_price(ticker) if ticker else None

    if current_price and entry_price and shares:
        unrealized = (current_price - entry_price) * shares
        pct = unrealized / (entry_price * shares) * 100
        arrow = "▲" if unrealized >= 0 else "▼"
        color = "#1e3a8a" if unrealized >= 0 else "#b91c1c"
        pnl_html = (
            f'<span style="color:{color};font-weight:600">{unrealized:+,.0f}円（{pct:+.2f}%）</span>'
            f'<span class="dtb-sub">含み損益</span>'
        )
    else:
        arrow = "・"
        pnl_html = '<span class="dtb-sub">含み損益 取得できず</span>'

    return f'<div class="dtb-row">{arrow} <b>{ticker} {name}</b> 保有中 {pnl_html}</div>'


# ---------------------------------------------------------------- 今日
with st.container(border=True):
    today_trades = db.get_trades_between(today, today)
    summary = analytics.summarize(today_trades)

    right_html = _pnl_inline_html(summary.total_pnl_jpy, summary.total_pnl_pct) if summary.has_data else "<div></div>"
    st.markdown(
        f'<div class="dtb-headrow">'
        f'<h3>☀️ TODAY <span class="dtb-sub" style="text-align:left;font-size:0.8rem">'
        f'{today.year}年{today.month}月{today.day}日（{WEEKDAY_JP[today.weekday()]}）</span></h3>'
        f'{right_html}'
        f'</div>',
        unsafe_allow_html=True,
    )

    # 決済済み（pnl_jpyあり）の銘柄は「保有中」表示から除く
    closed_tickers_today = {
        t.get("ticker") for t in today_trades
        if t.get("side") == "sell" and t.get("pnl_jpy") is not None
    }
    open_positions_today = [
        t for t in today_trades
        if t.get("side") == "buy" and t.get("status") in ("bought", "manual_bought")
        and t.get("ticker") not in closed_tickers_today
    ]

    if summary.has_data:
        for t in summary.trades:
            pnl = t["pnl_jpy"]
            pct = (pnl / (t["price"] * t["shares"]) * 100) if t.get("price") and t.get("shares") else None
            arrow = "▲" if pnl >= 0 else "▼"
            color = "#1e3a8a" if pnl >= 0 else "#b91c1c"
            pct_text = f"（{pct:+.2f}%）" if pct is not None else ""
            st.markdown(
                f'<div class="dtb-row">{arrow} <b>{t.get("ticker","")} {t.get("name","") or ""}</b> '
                f'<span style="color:{color};font-weight:600">{pnl:+,.0f}円{pct_text}</span></div>',
                unsafe_allow_html=True,
            )
        st.markdown(_stats_html(summary), unsafe_allow_html=True)
    elif not open_positions_today:
        pending = [t for t in today_trades if t.get("status") == "would_buy"]
        if pending:
            st.caption(f"シミュレーション（ログのみ）で {len(pending)} 件の「買い」判断がありました。実トレードはまだありません。")
        else:
            st.caption("本日はまだ実績がありません。")

    for t in open_positions_today:
        st.markdown(_open_position_row_html(t), unsafe_allow_html=True)
    if open_positions_today:
        st.caption("※ 含み損益はyfinanceの参考値です（15〜20分程度遅延の可能性）。実際の損益は決済後に確定します。")

# ---------------------------------------------------------------- 今月
month_start = today.replace(day=1)
month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
month_trades = db.get_trades_between(month_start, month_end)
month_summary = analytics.summarize(month_trades)

with st.container(border=True):
    right_html = (
        _pnl_inline_html(month_summary.total_pnl_jpy, month_summary.total_pnl_pct)
        if month_summary.has_data else "<div></div>"
    )
    st.markdown(
        f'<div class="dtb-headrow">'
        f'<h3>🗓️ MONTH <span class="dtb-sub" style="text-align:left;font-size:0.8rem">今月</span></h3>'
        f'{right_html}'
        f'</div>',
        unsafe_allow_html=True,
    )

    rows = []
    month_stats = []
    any_data = False
    for i in range(2, -1, -1):
        y, m = today.year, today.month - i
        while m <= 0:
            m += 12
            y -= 1
        m_start = date(y, m, 1)
        m_end = date(y, m, calendar.monthrange(y, m)[1])
        s = analytics.summarize(db.get_trades_between(m_start, m_end))
        if s.has_data:
            any_data = True
        pct = s.total_pnl_pct
        label = f"{s.total_pnl_jpy:+,.0f}円" + (f" ({pct:+.1f}%)" if pct is not None else "") if s.has_data else ""
        rows.append({"月": f"{m}月", "損益(円)": s.total_pnl_jpy, "label": label})
        win_rate = f"{s.win_rate_pct:.0f}%" if s.win_rate_pct is not None else "—"
        month_stats.append(
            f'<div class="m"><b>{m}月</b>{s.trade_count}件・勝率{win_rate}</div>'
        )

    if any_data:
        df = pd.DataFrame(rows)
        base = alt.Chart(df).encode(x=alt.X("月:N", sort=None, title=None))
        bars = base.mark_bar(color="#1e3a8a").encode(y=alt.Y("損益(円):Q", title=None))
        labels = base.mark_text(dy=-8, fontSize=11, color="#1e3a8a").encode(
            y=alt.Y("損益(円):Q"), text=alt.Text("label:N")
        )
        st.altair_chart((bars + labels).properties(height=140), use_container_width=True)
    else:
        st.caption("今月はまだ実績がありません。")

    st.markdown(f'<div class="dtb-month-stats">{"".join(month_stats)}</div>', unsafe_allow_html=True)

# ---------------------------------------------------------------- 今年
year_start, year_end = date(today.year, 1, 1), date(today.year, 12, 31)
year_trades = db.get_trades_between(year_start, year_end)
year_summary = analytics.summarize(year_trades)

with st.container(border=True):
    right_html = (
        _pnl_inline_html(year_summary.total_pnl_jpy, year_summary.total_pnl_pct)
        if year_summary.has_data else "<div></div>"
    )
    st.markdown(
        f'<div class="dtb-headrow">'
        f'<h3>📆 YEAR <span class="dtb-sub" style="text-align:left;font-size:0.8rem">今年</span></h3>'
        f'{right_html}'
        f'</div>',
        unsafe_allow_html=True,
    )

    if year_summary.has_data:
        by_month: dict[int, float] = {}
        for t in year_summary.trades:
            m = int(str(t["trade_date"])[5:7])
            by_month[m] = by_month.get(m, 0.0) + t["pnl_jpy"]
        cum, rows2 = 0.0, []
        for m in range(1, today.month + 1):
            cum += by_month.get(m, 0.0)
            rows2.append({"月": f"{m}月", "累積損益(円)": cum})
        df2 = pd.DataFrame(rows2)
        month_order = df2["月"].tolist()
        line = alt.Chart(df2).mark_line(color="#1e3a8a").encode(
            x=alt.X("月:N", sort=month_order, title=None),
            y=alt.Y("累積損益(円):Q", title=None),
        )
        st.altair_chart(line.properties(height=140), use_container_width=True)
    else:
        st.caption("今年はまだ実績がありません。")

    st.markdown(_stats_html(year_summary), unsafe_allow_html=True)
