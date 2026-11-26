#!/usr/bin/env python3
"""毎朝実行する想定のメインスクリプト（Stage A: log_onlyモード専用・yfinanceで価格を確認）。

## 段階導入（trade/strategy.md参照）

- **Stage A（このスクリプト・実装済み）**: kabuステーションAPIを一切使わず、stock-appのおすすめと
  yfinanceの価格データだけで「もし条件通りに動いたら何を買う/見送るか」をシミュレーションし、
  `daytrade_trades` にログを残す。**実際の注文は絶対に出さない。** 実行するだけならkabuステーションを
  起動していなくても、APIキーが無くても動く（yfinanceは無料・登録不要）。
- **Stage B（未実装）**: `common/kabu_client.py`（未検証ドラフト）を使い、kabuステーションの検証用API
  パスワードで実際の注文コードパスを確認する。mode=paperで動かす。
- **Stage C（未実装）**: 本番APIパスワードで実発注。mode=live、切替は社長のみ。

このスクリプトはmode設定に関わらず、常にStage A（発注しない）としてのみ動作する。
mode=paper/liveへの対応はStage B/Cの実装まで行わない。

使い方:
  python scripts/run_daily.py                # 今日の日付で実行
  python scripts/run_daily.py --date 2026-09-16   # 過去の日付で試す（recommendationsに記録がある日のみ）
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

import yfinance as yf

sys.path.append(str(Path(__file__).resolve().parent.parent))

from common import db, strategy_logic  # noqa: E402

try:  # Windows コンソールの文字化け対策
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

REQUIRED_FOR_SIMULATION = [
    "max_positions", "market_filter", "budget_per_position_jpy",
    "max_gap_up_pct", "take_profit_pct", "stop_loss_pct",
]


def _today_open_price(ticker: str, target_date: date) -> float | None:
    """yfinanceで対象日の始値を取得する。まだ確定していない/データが無ければNone。"""
    try:
        hist = yf.Ticker(f"{ticker}.T").history(period="5d", interval="1d")
    except Exception as exc:  # noqa: BLE001
        print(f"  [警告] {ticker}: yfinance取得失敗 ({exc})")
        return None
    if hist.empty:
        return None
    last_date = hist.index[-1].date()
    if last_date != target_date:
        return None  # 対象日のデータがまだ無い(まだ寄り付いていない/未来の日付)
    return float(hist.iloc[-1]["Open"])


def run(target_date: date) -> int:
    settings = db.get_settings()
    print(f"[run_daily] mode設定は「{settings.get('mode')}」ですが、このスクリプトは常にStage A"
          "（発注しない・yfinanceでシミュレーション）として動作します。")

    missing = [k for k in REQUIRED_FOR_SIMULATION if settings.get(k) is None]
    if missing:
        print("[run_daily] 次の設定が未確定のため、シミュレーションできません。設定画面で入力してください:")
        for m in missing:
            print(f"  - {m}")
        return 1

    candidates = db.get_today_recommendations(
        target_date, market_filter=settings["market_filter"], limit=settings["max_positions"]
    )
    if not candidates:
        print(f"[run_daily] {target_date} のおすすめはありません（stock-app未実行、または『おすすめ無し』の日）。")
        db.insert_trade_log({
            "trade_date": str(target_date), "ticker": None, "side": "buy",
            "order_type": "新規", "status": "skipped_no_candidate", "mode": "log_only",
            "note": "stock-appのおすすめが0件（未実行、または『おすすめ無し』の日）",
        })
        return 0

    print(f"[run_daily] {target_date} の候補: {len(candidates)}件")
    for c in candidates:
        ticker, name, prev_close = c["ticker"], c.get("name"), float(c["prev_close"])
        open_price = _today_open_price(ticker, target_date)
        confirmed = open_price is not None

        decision = strategy_logic.decide_entry(
            prev_close=prev_close,
            open_price=open_price,
            budget_jpy=float(settings["budget_per_position_jpy"]),
            max_gap_up_pct=float(settings["max_gap_up_pct"]),
            take_profit_pct=float(settings["take_profit_pct"]),
            stop_loss_pct=float(settings["stop_loss_pct"]),
            start_price_confirmed=confirmed,
        )

        print(f"  {ticker} {name or ''}: {decision.action} — {decision.reason}")

        log_row = {
            "trade_date": str(target_date),
            "ticker": ticker,
            "name": name,
            "side": "buy",
            "order_type": "新規",
            "price": decision.entry_price,
            "shares": decision.shares or None,
            "status": "would_buy" if decision.action == "buy" else "skipped",
            "mode": "log_only",
            "note": decision.reason,
        }
        db.insert_trade_log(log_row)

        if decision.action == "buy":
            print(f"    → 利確 {decision.take_profit_price}円 / 損切り {decision.stop_loss_price}円"
                  f"（{decision.shares}株、実際の注文はStage Bまで出しません）")

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", default=None, help="対象日(YYYY-MM-DD)。省略時は今日")
    args = ap.parse_args()

    target_date = datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else date.today()
    return run(target_date)


if __name__ == "__main__":
    raise SystemExit(main())
