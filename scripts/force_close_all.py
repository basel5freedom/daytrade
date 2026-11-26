#!/usr/bin/env python3
"""前引け前に、保有中の信用建玉のうち利確・損切りいずれのラインにも届かなかったものを
成行で強制決済する（無人実行・確認プロンプトなし）。

**2026-09-17新規作成。タスクスケジューラで毎日11:10頃に実行する想定。**
Claude/エージェントはこのスクリプトを実行しない（CLAUDE.md絶対ルール）。

## 背景
`run_live_once.py`が自動発注した損切りの逆指値、`watch_take_profit.py`が監視する利確ラインの
どちらにも届かないまま前引け（11:15）を迎える建玉が残ることがある（2026-09-17、5032の実例）。
このスクリプトは、その建玉を機械的に成行決済して1日を終わらせる「最後の安全網」。

## このスクリプトがすること
1. /positions ですべての信用建玉を確認する（複数あれば全部処理する）
2. 各建玉について、/orders でその銘柄の未決済の注文（損切りの逆指値など）を探し、
   見つかればキャンセルする（同一建玉に複数の返済注文を出せないため必須の手順。
   すでに約定・失効済みの注文へのキャンセル試行はエラーを無視して続行する）
3. 成行の信用返済注文を送信して建玉を決済する
4. 結果を daytrade_trades（mode=live, status=force_closed）に記録する

建玉が無ければ何もせず終了する（通常運転で、利確 or 損切りで既に決済済みならこれが通常ケース）。

**2026-09-24追加: 休場日チェック。** run_live_once.pyに休場日チェックが無く、2026-09-22
（国民の休日）・2026-09-23（秋分の日）に誤発注した事故を受けて、こちらにも同じチェックを追加。

**2026-09-24追加: 約定価格・損益の自動記録。** 従来はここで送る成行注文の約定価格が
分からないため`pnl_jpy`（ダッシュボードの実績集計条件）を記録できず、決済のたびに社長が
kabuステーション画面を見て手動入力する必要があった（6597 ＨＰＣシステムズの実例で発覚）。
発注後に`/orders`をポーリングして実際の約定単価・数量を取得し、`pnl_jpy`付きで自動記録するよう変更。

前提:
  - kabuステーションが起動・ログイン済み、APIが有効
  - .env に KABU_API_PASSWORD（本番用）を設定済み

使い方:
  python scripts/force_close_all.py
"""
from __future__ import annotations

import sys
import time as time_module
from datetime import date
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import jpholiday  # noqa: E402
from common import db  # noqa: E402
from common.kabu_client import KabuClient  # noqa: E402

try:  # Windows コンソールの文字化け対策
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
SIDE_SELL = "1"
FRONT_ORDER_TYPE_MARKET = 10
YEAR_END_HOLIDAYS = {(12, 31), (1, 1), (1, 2), (1, 3)}


def _is_market_holiday(d: date) -> bool:
    """東証が休場の日か判定する（2026-09-24追加。run_live_once.pyと同じロジック）。"""
    if d.weekday() >= 5:  # 土曜(5)・日曜(6)
        return True
    if (d.month, d.day) in YEAR_END_HOLIDAYS:
        return True
    return jpholiday.is_holiday(d)


def _load_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ORDER_STATE_DONE = 5  # /orders の State: 5=終了（発注エラー・取消済・全約定・失効・期限切れ）。それ以外はまだ生きている可能性がある
FILL_WAIT_ATTEMPTS = 10
FILL_WAIT_INTERVAL_SEC = 2


def _find_execution(client: KabuClient, order_id: str) -> tuple[float, int] | None:
    """指定した注文IDが約定済みなら (加重平均約定単価, 合計約定数量) を返す。未約定ならNone。

    GET /orders の各注文明細（Details配列）で RecType=8 が「約定」を表す
    （公式Goクライアント go-kabusapi の OrderDetail 定義で確認。watch_take_profit.pyと同じロジック）。
    """
    orders = client.get_orders(product=2)
    for o in orders:
        if str(o.get("ID")) != str(order_id):
            continue
        fills = [d for d in (o.get("Details") or []) if int(d.get("RecType", 0)) == 8]
        if not fills:
            return None
        total_qty = sum(int(float(d.get("Qty", 0))) for d in fills)
        if total_qty <= 0:
            return None
        total_value = sum(float(d.get("Price", 0)) * float(d.get("Qty", 0)) for d in fills)
        return total_value / total_qty, total_qty
    return None


def _cancel_open_orders_for_symbol(client: KabuClient, symbol: str) -> None:
    try:
        orders = client.get_orders(product=2)
    except Exception as exc:  # noqa: BLE001
        print(f"  /orders の取得に失敗しました（キャンセルをスキップして決済を試みます）: {exc}")
        return
    for o in orders:
        if str(o.get("Symbol")) != str(symbol):
            continue
        if int(o.get("State", ORDER_STATE_DONE)) == ORDER_STATE_DONE:
            continue  # すでに終了（約定・取消・失効等）している注文はキャンセル不要
        order_id = o.get("ID")
        if not order_id:
            continue
        try:
            result = client.cancel_order(order_id=order_id)
            print(f"  既存注文（{order_id}）をキャンセルしました: {result}")
        except Exception as exc:  # noqa: BLE001
            # すでに約定・失効・取消済みの注文へのキャンセル試行は失敗して当然なので無視する
            print(f"  既存注文（{order_id}）のキャンセル試行: {exc}（約定済み等の可能性。無視して続行）")


def main() -> int:
    today = date.today()
    if _is_market_holiday(today):
        print(f"{today}（{'月火水木金土日'[today.weekday()]}曜）は東証休場日のため終了します。"
              "強制決済は行いません。")
        return 0

    env = _load_env(ENV_PATH)
    password = env.get("KABU_API_PASSWORD")
    if not password:
        print(f"KABU_API_PASSWORD が {ENV_PATH} に設定されていません。")
        return 1

    client = KabuClient(api_password=password, paper=False)

    print("保有建玉を確認します...")
    try:
        positions = client.get_positions(product=2)
    except Exception as exc:  # noqa: BLE001
        print(f"建玉の取得に失敗しました: {exc}")
        return 1

    open_positions = [p for p in positions if int(float(p.get("LeavesQty", p.get("Qty", 0)))) > 0]
    if not open_positions:
        print("保有中の信用建玉はありませんでした（すでに利確・損切りで決済済み）。何もしません。")
        return 0

    today = date.today()
    exit_code = 0
    for pos in open_positions:
        symbol = pos.get("Symbol")
        name = pos.get("SymbolName", "")
        exchange = int(pos.get("Exchange", 1))
        leaves_qty = int(float(pos.get("LeavesQty", pos.get("Qty", 0))))
        margin_trade_type = int(pos.get("MarginTradeType", 3))
        entry_price = pos.get("Price")
        hold_id = pos.get("ExecutionID")

        print(f"\n対象建玉: {symbol} {name} / {leaves_qty}株 / 建値: {entry_price}円 / 建玉ID: {hold_id}")
        if not hold_id:
            print("  建玉ID（ExecutionID）が取得できませんでした。この建玉はスキップします。")
            exit_code = 1
            continue

        print("  既存の未決済注文（損切りの逆指値など）をキャンセルします...")
        _cancel_open_orders_for_symbol(client, symbol)

        print("  成行で強制決済します...")
        try:
            result = client.send_margin_close_order(
                symbol=symbol, exchange=exchange, side=SIDE_SELL, qty=leaves_qty,
                hold_id=hold_id, margin_trade_type=margin_trade_type,
                front_order_type=FRONT_ORDER_TYPE_MARKET, price=0,
            )
            print(f"  結果: {result}")

            order_id = result.get("OrderId")
            fill = None
            if order_id:
                print("  約定価格の確定を待ちます...")
                for _ in range(FILL_WAIT_ATTEMPTS):
                    time_module.sleep(FILL_WAIT_INTERVAL_SEC)
                    try:
                        fill = _find_execution(client, order_id)
                    except Exception as exc:  # noqa: BLE001
                        print(f"  約定確認に失敗しました（次回リトライ）: {exc}")
                        continue
                    if fill:
                        break

            if fill:
                exec_price, exec_qty = fill
                pnl_jpy = (exec_price - float(entry_price)) * exec_qty if entry_price else None
                pnl_text = f"（概算損益 {pnl_jpy:+,.0f}円）" if pnl_jpy is not None else ""
                print(f"  約定確認: 単価{exec_price}円 / 数量{exec_qty}株{pnl_text}")
                db.insert_trade_log({
                    "trade_date": str(today), "ticker": symbol, "name": name, "side": "sell",
                    "order_type": "成行", "price": exec_price, "shares": exec_qty,
                    "status": "force_closed", "mode": "live", "pnl_jpy": pnl_jpy,
                    "note": f"利確・損切りいずれのラインにも未到達のまま、前引け前の自動タスクで"
                            f"強制決済（成行）。建値{entry_price}円。注文結果: {result}",
                })
            else:
                print("  約定価格を自動確認できませんでした。kabuステーションの画面で確認し、"
                      "daytrade_tradesのprice/pnl_jpyを手動で入力してください。")
                db.insert_trade_log({
                    "trade_date": str(today), "ticker": symbol, "name": name, "side": "sell",
                    "order_type": "成行", "shares": leaves_qty,
                    "status": "force_closed", "mode": "live",
                    "note": f"利確・損切りいずれのラインにも未到達のまま、前引け前の自動タスクで"
                            f"強制決済（成行）。建値{entry_price}円。注文結果: {result}。"
                            "約定価格は自動取得できず（kabuステーション画面で確認・pnl_jpyの手動記録が必要）。",
                })
        except Exception as exc:  # noqa: BLE001
            print(f"  発注失敗: {exc}")
            print("  kabuステーションの画面で手動決済してください。")
            exit_code = 1

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
