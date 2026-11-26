"""取引履歴ページ。daytrade_trades の全件を表示する（実トレード・シミュレーションログとも）。"""
from __future__ import annotations

import datetime as dt

import pandas as pd
import streamlit as st

from common import db
from common.style import inject

inject()

JST = dt.timezone(dt.timedelta(hours=9))

MODE_LABEL = {"log_only": "ログのみ", "paper": "検証用", "live": "本番"}
SIDE_LABEL = {"buy": "買い", "sell": "売り"}
STATUS_LABEL = {
    "would_buy": "買い判断（シミュレーション）",
    "skipped": "見送り",
    "skipped_no_candidate": "候補なし",
    "bought": "買い約定",
    "rejected": "発注失敗",
    "stop_placed": "損切り注文設定",
    "stop_executed": "損切り執行",
    "stop_executed_unknown_price": "損切り執行（価格未確認）",
    "take_profit_placed": "利確注文送信",
    "take_profit_executed": "利確執行",
    "force_closed": "強制決済",
    "manual_bought": "手動買い",
    "manual_closed": "手動決済",
    "open": "保有中",
    "closed": "決済済み",
}


def _format_number(value) -> str:
    if value is None:
        return ""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num == int(num):
        return f"{int(num):,}"
    return f"{num:,.1f}"

COLUMN_ORDER = [
    "取引日", "記録日時", "モード", "銘柄コード", "銘柄名", "売買",
    "注文種別", "ステータス", "価格", "株数", "損益(円)", "備考",
]


def _format_created_at(value) -> str:
    if not value:
        return ""
    try:
        d = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(JST).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return str(value)


def _to_rows(trades: list[dict]) -> list[dict]:
    rows = []
    for t in trades:
        rows.append({
            "取引日": t.get("trade_date"),
            "記録日時": _format_created_at(t.get("created_at")),
            "モード": MODE_LABEL.get(t.get("mode"), t.get("mode") or ""),
            "銘柄コード": t.get("ticker") or "",
            "銘柄名": t.get("name") or "",
            "売買": SIDE_LABEL.get(t.get("side"), t.get("side") or ""),
            "注文種別": t.get("order_type") or "",
            "ステータス": STATUS_LABEL.get(t.get("status"), t.get("status") or ""),
            "価格": _format_number(t.get("price")),
            "株数": t.get("shares"),
            "損益(円)": _format_number(t.get("pnl_jpy")),
            "備考": t.get("note") or "",
        })
    return rows


st.title("📋 取引履歴")
st.caption("実トレードのほか、ログのみモードのシミュレーション結果も表示されます。")

trades = db.get_trade_history(limit=200)
if not trades:
    st.info("まだ記録がありません。")
else:
    mode_options = ["log_only", "paper", "live"]
    mode_filter = st.multiselect(
        "モードで絞り込み", options=mode_options,
        default=mode_options,
        format_func=lambda m: MODE_LABEL.get(m, m),
    )
    filtered = [t for t in trades if t.get("mode") in mode_filter] if mode_filter else trades
    df = pd.DataFrame(_to_rows(filtered))
    if not df.empty:
        df = df[COLUMN_ORDER]
    st.dataframe(df, use_container_width=True, hide_index=True)
