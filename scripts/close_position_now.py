#!/usr/bin/env python3
"""保有中の信用建玉を、いますぐ成行で強制決済する（確認プロンプト付き）。

**これは自動化スクリプトではなく、社長が対話的に実行するためのものです。**
Claude/エージェントはこのスクリプトを実行しない（CLAUDE.md絶対ルール）。

## 想定シーン（2026-09-17〜）
`watch_take_profit.py`が利確ラインに到達しないまま`--end-time`（前場引け前）を迎えて終了した
場合など、「利確・損切りどちらのラインにも届かなかった建玉を、前引けまでに手動で成行決済したい」
ときに使う。まだ資産運用ページの`README.md`が言う「11:15の強制決済の自動化」自体（毎日決まった
時刻に自動実行する仕組み）は実装していない。このスクリプトは、社長が「いま決済する」と判断した
瞬間に対話的に使うツール。

## このスクリプトがすること
1. /positions から該当銘柄の建玉を検索し、内容を表示する
2. `--cancel-order-id` が指定されていれば、まずその注文（既存の損切り逆指値など）をキャンセルする
   （同一建玉に複数の返済注文は出せないため、生きた予約注文があれば先にキャンセルが必須）
3. 決済内容を表示して確認プロンプトを出す
4. yと答えたら、成行の信用返済注文を送信する
5. 結果を daytrade_trades（mode=live, status=closed）に記録する

前提:
  - kabuステーションが起動・ログイン済み、APIが有効
  - .env に KABU_API_PASSWORD（本番用）を設定済み

使い方:
  python scripts/close_position_now.py --symbol 5032 --cancel-order-id 20260917A02N38524792
  （キャンセルすべき既存注文が無ければ --cancel-order-id は省略可）
"""
from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", required=True, help="銘柄コード（例: 5032）")
    ap.add_argument("--cancel-order-id", default=None,
                     help="先にキャンセルすべき既存の予約注文のOrderId（損切り逆指値など。無ければ省略可）")
    args = ap.parse_args()

    env = _load_env(ENV_PATH)
    password = env.get("KABU_API_PASSWORD")
    if not password:
        print(f"KABU_API_PASSWORD が {ENV_PATH} に設定されていません。")
        return 1

    client = KabuClient(api_password=password, paper=False)

    print("保有建玉を確認します...")
    positions = client.get_positions(product=2)
    matches = [p for p in positions if str(p.get("Symbol")) == str(args.symbol)]
    if not matches:
        print(f"銘柄 {args.symbol} の信用建玉が見つかりませんでした（すでに決済済みの可能性があります）。")
        return 1
    if len(matches) > 1:
        print(f"銘柄 {args.symbol} の建玉が複数見つかりました。このスクリプトは複数建玉には未対応です。")
        for p in matches:
            print(f"  {p}")
        return 1

    pos = matches[0]
    exchange = int(pos.get("Exchange", 1))
    leaves_qty = int(float(pos.get("LeavesQty", pos.get("Qty", 0))))
    margin_trade_type = int(pos.get("MarginTradeType", 3))
    entry_price = pos.get("Price")
    name = pos.get("SymbolName", "")
    hold_id = pos.get("ExecutionID")

    if leaves_qty <= 0:
        print(f"建玉の残数量が0以下です（LeavesQty={leaves_qty}）。すでに決済済みの可能性があります。")
        return 1
    if not hold_id:
        print(f"建玉ID（ExecutionID）が取得できませんでした。/positionsの応答を確認してください: {pos}")
        return 1

    print(f"\n対象建玉: {args.symbol} {name} / 数量: {leaves_qty}株 / 建値: {entry_price}円 / "
          f"Exchange: {exchange} / 建玉ID: {hold_id}")
    print(f"\nこれから行うこと:")
    if args.cancel_order_id:
        print(f"  1. 既存の予約注文（OrderId: {args.cancel_order_id}）をキャンセル")
        print(f"  2. 成行の売り注文で{leaves_qty}株を信用返済（強制決済）")
    else:
        print(f"  1. 成行の売り注文で{leaves_qty}株を信用返済（強制決済）")
    answer = input("\nこの内容で今すぐ成行決済しますか？ [y/N]: ").strip().lower()
    if answer != "y":
        print("中断しました（決済していません）。")
        return 0

    if args.cancel_order_id:
        print(f"\n既存注文（{args.cancel_order_id}）をキャンセルします...")
        try:
            cancel_result = client.cancel_order(order_id=args.cancel_order_id)
            print(f"  キャンセル結果: {cancel_result}")
        except Exception as exc:  # noqa: BLE001
            print(f"キャンセル失敗: {exc}")
            print("既存の予約注文が残っている可能性があります。kabuステーション画面で確認してください。")
            return 1

    print("\n成行で決済注文を送信します...")
    try:
        result = client.send_margin_close_order(
            symbol=args.symbol, exchange=exchange, side=SIDE_SELL, qty=leaves_qty,
            hold_id=hold_id, margin_trade_type=margin_trade_type,
            front_order_type=FRONT_ORDER_TYPE_MARKET, price=0,
        )
        print(f"結果: {result}")
        db.insert_trade_log({
            "trade_date": str(date.today()), "ticker": args.symbol, "name": name, "side": "sell",
            "order_type": "成行", "shares": leaves_qty,
            "status": "closed", "mode": "live",
            "note": f"利確・損切りいずれのラインにも未到達のまま前引け前後で強制決済（成行）。"
                    f"建値{entry_price}円。既存予約注文キャンセル: {args.cancel_order_id or 'なし'}。"
                    f"注文結果: {result}",
        })
        print("\nkabuステーションの画面で、約定を確認してください。")
    except Exception as exc:  # noqa: BLE001
        print(f"発注失敗: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
