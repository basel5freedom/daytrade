"""チャート画面。その日に購入した銘柄の値動きを、購入価格・利確値・損切値・売却価格と
あわせて折れ線グラフで振り返る（2026-09-27新設）。

kabuステーションAPIには過去の分足を返すエンドポイントが無く（リアルタイムの現在値・
その日の高値/安値/始値のスナップショットのみ）、自前で日中ずっとポーリングして記録する
仕組みも無いため、株価の時系列データは yfinance（5分足）で代用する。
本番の売買判断には使っていない既存の`run_daily.py`（Stage Aシミュレーション）と同じ
データソースで、15〜20分程度遅延している可能性がある「値動きを振り返るための参考表示」。

購入価格・売却価格は daytrade_trades の実測値（買い注文・決済注文の記録）から、
損切値は同日の`stop_placed`行の価格から、利確値は買い注文記録時のnoteに埋め込まれた
「利確目安◯◯円」という文字列から、それぞれ取得する。手動売買（社長がkabuステーション
画面から直接発注した分）は利確値・損切値の概念が無いため、その線は表示しない。
"""
from __future__ import annotations

import datetime as dt
import re

import altair as alt
import pandas as pd
import streamlit as st
import yfinance as yf

from common import db
from common.style import inject

inject()

MARKET_OPEN = dt.time(9, 0)
MARKET_CLOSE = dt.time(15, 30)

REF_COLORS = {
    "購入価格": "#f97316",
    "利確値": "#15803d",
    "損切値": "#b91c1c",
    "売却価格": "#7c3aed",
}
REF_DASH = {
    "購入価格": [1, 0],
    "利確値": [4, 4],
    "損切値": [4, 4],
    "売却価格": [1, 0],
}

st.title("📊 チャート")
st.caption(
    "その日に購入した銘柄の値動きを振り返る画面です（yfinanceの5分足を使用・"
    "15〜20分程度の遅延がある場合があります）。発注判断には使いません。"
)

target_date = st.date_input("日付", value=dt.date.today())

trades = db.get_trades_between(target_date, target_date)
buy_rows = [t for t in trades if t.get("side") == "buy"]

if not buy_rows:
    st.info(f"{target_date} の購入記録がありません。")
    st.stop()

ticker_options = {f'{t["ticker"]} {t.get("name") or ""}'.strip(): t["ticker"] for t in buy_rows}
label = st.selectbox("銘柄", options=list(ticker_options.keys()))
ticker = ticker_options[label]
buy_row = next(t for t in buy_rows if t["ticker"] == ticker)

entry_price = buy_row.get("price")

sell_rows = [
    t for t in trades
    if t.get("side") == "sell" and t.get("ticker") == ticker and t.get("pnl_jpy") is not None
]
exit_price = sell_rows[0].get("price") if sell_rows else None

stop_rows = [
    t for t in trades
    if t.get("side") == "sell" and t.get("ticker") == ticker and t.get("status") == "stop_placed"
]
stop_loss_price = stop_rows[0].get("price") if stop_rows else None

take_profit_price = None
match = re.search(r"利確目安([\d,]+\.?\d*)円", buy_row.get("note") or "")
if match:
    take_profit_price = float(match.group(1).replace(",", ""))

try:
    hist = yf.Ticker(f"{ticker}.T").history(
        start=target_date, end=target_date + dt.timedelta(days=1), interval="5m",
    )
except Exception as exc:  # noqa: BLE001
    st.error(f"株価データの取得に失敗しました: {exc}")
    st.stop()

if hist.empty:
    st.warning(
        "この日の株価データを取得できませんでした（yfinance非対応の銘柄か、"
        "データがまだ配信されていない可能性があります）。"
    )
    st.stop()

if hist.index.tz is None:
    hist = hist.tz_localize("Asia/Tokyo")
else:
    hist = hist.tz_convert("Asia/Tokyo")
hist = hist.between_time(MARKET_OPEN, MARKET_CLOSE)

day_open = float(hist["Open"].iloc[0])
day_high = float(hist["High"].max())
day_low = float(hist["Low"].min())
day_close = float(hist["Close"].iloc[-1])
close_pct = (day_close - day_open) / day_open * 100 if day_open else None
close_pct_text = f"（{close_pct:+.1f}%）" if close_pct is not None else ""

st.caption(
    f"始値：{day_open:,.0f}円 ／ 高値：{day_high:,.0f}円 ／ "
    f"安値：{day_low:,.0f}円 ／ 終値：{day_close:,.0f}円{close_pct_text}"
)

price_df = hist.reset_index()[["Datetime", "Open", "Close"]].rename(columns={"Datetime": "時刻"})
price_df["価格"] = price_df["Close"]
# 折れ線の最初の点だけは始値（Open）にする。Closeのままだと最初の5分足の終値になり、
# 上のメトリクス表示の「始値」とグラフの起点がずれて見えるため（2026-09-27判明）。
price_df.loc[price_df.index[0], "価格"] = price_df.loc[price_df.index[0], "Open"]
price_df = price_df[["時刻", "価格"]]

AXIS_FONT_SIZE = 11

line = alt.Chart(price_df).mark_line(color="#1e3a8a", size=3).encode(
    x=alt.X(
        "時刻:T", title=None,
        axis=alt.Axis(format="%H:%M", labelFontSize=AXIS_FONT_SIZE),
    ),
    y=alt.Y(
        "価格:Q", title="株価(円)", scale=alt.Scale(zero=False),
        axis=alt.Axis(format=",.0f"),
    ),
)

ref_values = {
    "購入価格": entry_price,
    "利確値": take_profit_price,
    "損切値": stop_loss_price,
    "売却価格": exit_price,
}
ref_rows = [{"項目": k, "価格": v} for k, v in ref_values.items() if v is not None]

chart = line
if ref_rows:
    ref_df = pd.DataFrame(ref_rows)
    rules = alt.Chart(ref_df).mark_rule(size=2).encode(
        y="価格:Q",
        color=alt.Color(
            "項目:N",
            scale=alt.Scale(domain=list(REF_COLORS.keys()), range=list(REF_COLORS.values())),
            legend=alt.Legend(title=None, orient="bottom", labelFontSize=AXIS_FONT_SIZE),
        ),
        strokeDash=alt.StrokeDash(
            "項目:N",
            scale=alt.Scale(domain=list(REF_DASH.keys()), range=list(REF_DASH.values())),
            legend=None,
        ),
    )
    chart = line + rules

st.altair_chart(chart.properties(height=380), use_container_width=True)

info_bits = []
for k, v in ref_values.items():
    if v is None:
        continue
    if k == "売却価格" and entry_price is not None:
        diff = v - entry_price
        info_bits.append(f"{k} {v:,.0f}円（{diff:+,.0f}円）")
    else:
        info_bits.append(f"{k} {v:,.0f}円")
if info_bits:
    st.caption(" ／ ".join(info_bits))
if take_profit_price is None and stop_loss_price is None:
    st.caption("（この銘柄は手動売買のため利確値・損切値の記録がありません）")
