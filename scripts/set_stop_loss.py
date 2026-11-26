#!/usr/bin/env python3
"""保有中の信用建玉に対して、損切り（逆指値）注文だけをAPIで自動発注する（確認プロンプト付き）。

**これは自動化スクリプトではなく、社長が対話的に実行するためのものです。**
Claude/エージェントはこのスクリプトを実行しない（CLAUDE.md絶対ルール）。

## 背景（2026-09-16）
kabuステーションAPIは、GUIの「時間指定W指値」に相当するOCO注文（利確・損切りをセットで出す注文）を
公式にはサポートしていない（kabu.com公式GitHub Issueで社内検討中と回答、2025年末時点で進捗未定）。
そのため、まずは**リスク管理上もっとも重要な損切り（逆指値）だけ**をAPIで自動化する。
利確は引き続きkabuステーションの画面から手動で指値を置く運用とする。

## このスクリプトがすること
1. 本番の /positions から該当銘柄の建玉を検索し、内容を表示する
2. 損切りの逆指値注文の内容を表示して確認プロンプトを出す
3. yと答えたときだけ、実際に逆指値注文を送信する
4. 結果を daytrade_trades（mode=live, status=stop_placed）に記録する

## このスクリプトがしないこと
- 利確（指値）は出さない。引き続き手動でkabuステーションの画面から設定すること
- 11:15の強制決済もしない

前提:
  - kabuステーションが起動・ログイン済み、APIが有効
  - .env に KABU_API_PASSWORD（本番用）を設定済み
  - 対象の建玉がすでに存在すること（このスクリプトは新規売買はしない）

使い方:
  python scripts/set_stop_loss.py --symbol 6779 --stop-price 2898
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
CASH_MARGIN_CLOSE = 3   # 信用返済
UNDER_OVER_BELOW = 1    # トリガー価格「以下」で発動＝損切り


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
    ap.add_argument("--symbol", required=True, help="銘柄コード（例: 6779）")
    ap.add_argument("--stop-price", required=True, type=float, help="この価格以下になったら成行で損切り")
    args = ap.parse_args()

    env = _load_env(ENV_PATH)
    password = env.get("KABU_API_PASSWORD")
    if not password:
        print(f"KABU_API_PASSWORD が {ENV_PATH} に設定されていません。")
        return 1

    client = KabuClient(api_password=password, paper=False)

    print("保有建玉を確認します...")
    positions = client.get_positions(product=2)  # 2=信用
    matches = [p for p in positions if str(p.get("Symbol")) == str(args.symbol)]
    if not matches:
        print(f"銘柄 {args.symbol} の信用建玉が見つかりませんでした。")
        print("kabuステーションの画面で建玉があるか、product指定が正しいか確認してください。")
        return 1
    if len(matches) > 1:
        print(f"銘柄 {args.symbol} の建玉が複数見つかりました。内容を確認してください:")
        for p in matches:
            print(f"  {p}")
        print("このスクリプトは複数建玉には未対応です。手動で対応してください。")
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
          f"MarginTradeType: {margin_trade_type} / Exchange: {exchange} / 建玉ID: {hold_id}")
    print(f"\n損切り注文の内容:")
    print(f"  銘柄: {args.symbol} {name} / 数量: {leaves_qty}株 / 執行: 逆指値（本番・実資金）")
    print(f"  トリガー: 株価が {args.stop_price}円以下になったら → 成行で信用返済（売り）")
    print("  ※ 利確（指値）はこのスクリプトでは出しません。引き続き画面から手動で設定してください。")
    answer = input("\n本当にこの内容で損切りの逆指値注文を送信しますか？ [y/N]: ").strip().lower()
    if answer != "y":
        print("中断しました（発注していません）。")
        return 0

    print("\n発注します...")
    try:
        result = client.send_margin_stop_order(
            symbol=args.symbol, exchange=exchange, side=SIDE_SELL, qty=leaves_qty,
            trigger_price=args.stop_price, margin_trade_type=margin_trade_type,
            cash_margin=CASH_MARGIN_CLOSE, hold_id=hold_id, under_over=UNDER_OVER_BELOW,
        )
        print(f"結果: {result}")
        db.insert_trade_log({
            "trade_date": str(date.today()), "ticker": args.symbol, "name": name, "side": "sell",
            "order_type": "逆指値", "price": args.stop_price, "shares": leaves_qty,
            "status": "stop_placed", "mode": "live",
            "note": f"損切り逆指値をAPIで発注（建値{entry_price}円）。注文結果: {result}",
        })
        print("\nkabuステーションの画面で、注文が意図通り登録されているか確認してください。")
    except Exception as exc:  # noqa: BLE001
        print(f"発注失敗: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
