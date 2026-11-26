#!/usr/bin/env python3
"""kabuステーション検証用APIへの接続テスト（読み取り専用・発注は一切しない）。

**このスクリプトは社長が実行してください。** Claude/エージェントはkabuステーションの
操作を一切しない方針のため（docs/decisions/0005）、このスクリプトの実行と、
出てきた結果の共有をお願いします。結果を見て、common/kabu_client.py の項目名が
実際のAPIレスポンスと合っているか確認・修正します。

前提:
  - kabuステーションが起動していて、ログイン済み
  - システム設定 > API で「APIを利用する」がON、検証用/本番用APIパスワードが設定済み
  - .env に KABU_API_PASSWORD_PAPER（検証用）または KABU_API_PASSWORD（本番用）を設定済み

使い方:
  cd daytrade（クローンしたフォルダ名）
  python scripts/test_kabu_connection.py                     # 検証用(paper)でトヨタ自動車(7203)を確認
  python scripts/test_kabu_connection.py --symbol 9984        # 銘柄を指定
  python scripts/test_kabu_connection.py --production         # 本番用パスワードで確認
                                                                # （board/positionsのみ・発注は一切しない）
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
    ap.add_argument("--production", action="store_true",
                     help="本番用パスワード(KABU_API_PASSWORD)・本番ポートで確認する（board/positionsのみ・発注はしない）")
    args = ap.parse_args()

    env = _load_env(ENV_PATH)
    env_key = "KABU_API_PASSWORD" if args.production else "KABU_API_PASSWORD_PAPER"
    password = env.get(env_key)
    if not password:
        print(f"{env_key} が {ENV_PATH} に設定されていません。.env.example を参考に設定してください。")
        return 1

    if args.production:
        print("⚠️ 本番用パスワード・本番ポートで接続します（board/positionsの読み取りのみ・発注はしません）。")
    client = KabuClient(api_password=password, paper=not args.production)

    print("① トークン取得を試します（POST /token）...")
    try:
        token = client.get_token()
        print(f"   → 成功。トークン: {token[:8]}...（以下省略）")
    except Exception as exc:  # noqa: BLE001
        print(f"   → 失敗: {exc}")
        print("   kabuステーションが起動しているか、APIが有効か、パスワードが正しいか確認してください。")
        return 1

    print(f"② 銘柄情報を取得します（GET /board/{args.symbol}@1）...")
    try:
        board = client.get_board(args.symbol, exchange=1)
        print("   → 成功。レスポンス全体（このJSONをそのまま教えてください）:")
        print(json.dumps(board, ensure_ascii=False, indent=2))
    except Exception as exc:  # noqa: BLE001
        print(f"   → 失敗: {exc}")
        return 1

    print("\n③ 保有建玉一覧を取得します（GET /positions）...")
    try:
        positions = client.get_positions()
        print(f"   → 成功。件数: {len(positions)}")
        if positions:
            print(json.dumps(positions[0], ensure_ascii=False, indent=2))
    except Exception as exc:  # noqa: BLE001
        print(f"   → 失敗: {exc}")

    print("\n※ 発注(sendorder)はこのスクリプトでは一切呼んでいません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
