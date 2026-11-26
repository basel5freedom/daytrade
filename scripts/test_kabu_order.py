#!/usr/bin/env python3
"""kabuステーション検証用環境への発注テスト（信用新規・成行・少数株）。

**このスクリプトは社長が実行してください。** 発注(sendorder)を実際に呼び出す、
これまでで最も踏み込んだテストです。Claude/エージェントはkabuステーションの操作・
発注を一切しない方針のため（docs/decisions/0005）、実行と結果の共有をお願いします。

## 安全対策
- **検証用環境（ポート18081・KABU_API_PASSWORD_PAPER）専用。本番に切り替えるオプションは無い**
  （このスクリプトには --production を実装していない）
- 実行時に確認プロンプトが出る（y以外を入力すれば中断できる）
- デフォルトは 7203(トヨタ自動車)・100株・成行・信用新規・デイトレ区分。他の値を試したい場合は
  引数で変更可能

前提:
  - kabuステーションが起動していて、ログイン済み
  - .env に KABU_API_PASSWORD_PAPER を設定済み（検証用APIパスワード）

使い方:
  cd daytrade（クローンしたフォルダ名）
  python scripts/test_kabu_order.py                       # 確認プロンプトが出る
  python scripts/test_kabu_order.py --symbol 9984 --qty 100
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from common.kabu_client import KabuClient  # noqa: E402

try:  # Windows コンソールの文字化け対策
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

# kabuステーションAPIの主な列挙値（一般的な仕様。実レスポンスで要検証）
SIDE_BUY = "2"
CASH_MARGIN_NEW = 2          # 信用新規
MARGIN_TRADE_TYPE_DAYTRADE = 3   # 一般信用(デイトレ)
FRONT_ORDER_TYPE_MARKET = 10     # 成行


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
    ap.add_argument("--symbol", default="7203", help="銘柄コード（デフォルト: 7203＝トヨタ自動車）")
    ap.add_argument("--qty", type=int, default=100, help="株数（デフォルト: 100株＝1単元）")
    ap.add_argument("--yes", action="store_true", help="確認プロンプトを省略する（自動化用。通常は付けない）")
    args = ap.parse_args()

    env = _load_env(ENV_PATH)
    password = env.get("KABU_API_PASSWORD_PAPER")
    if not password:
        print(f"KABU_API_PASSWORD_PAPER が {ENV_PATH} に設定されていません。")
        return 1

    print("=" * 60)
    print("これから【検証用環境（本番ではない）】に信用新規・成行の買い注文を送ります。")
    print(f"  銘柄: {args.symbol} / 株数: {args.qty} / 区分: 信用新規（デイトレ）/ 執行: 成行")
    print("本番環境・実資金には一切影響しません（このスクリプトは検証用専用です）。")
    print("=" * 60)

    if not args.yes:
        answer = input("続けますか？ [y/N]: ").strip().lower()
        if answer != "y":
            print("中断しました。")
            return 0

    client = KabuClient(api_password=password, paper=True)

    print("\n① 発注します（POST /sendorder）...")
    try:
        result = client.send_margin_order(
            symbol=args.symbol,
            exchange=9,  # SOR。東証(1)直指定は信用新規APIでCode:100368になる（2026-09-15判明）
            side=SIDE_BUY,
            qty=args.qty,
            price=0,  # 成行のときは0
            margin_trade_type=MARGIN_TRADE_TYPE_DAYTRADE,
            cash_margin=CASH_MARGIN_NEW,
            front_order_type=FRONT_ORDER_TYPE_MARKET,
        )
        print("   → 成功。レスポンス（このJSONをそのまま教えてください）:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as exc:  # noqa: BLE001
        print(f"   → 失敗: {exc}")
        print("   エラーメッセージの本文もそのまま教えてください（原因を切り分けます）。")
        return 1

    print("\n② 注文一覧を確認します（GET /orders）...")
    try:
        orders = client.get_orders()
        print(json.dumps(orders, ensure_ascii=False, indent=2))
    except Exception as exc:  # noqa: BLE001
        print(f"   → 失敗: {exc}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
