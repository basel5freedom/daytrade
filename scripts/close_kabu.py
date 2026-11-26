#!/usr/bin/env python3
"""kabuステーションを終了する（毎晩のタスクスケジューラ登録用）。

## 背景（2026-09-17）
kabuステーションは毎朝6:15頃、kabu.com側のシステムメンテナンスでログアウトされるが、
**プロセス自体は中途半端な状態で残り続けることがある**と判明した。これが原因で、翌朝の
`auto_login_kabu.py`が「起動済みかどうか」を誤判定し、kabuステーション自身の二重起動防止
ダイアログを誘発して自動化が止まる不具合が発生した。

対策として、`auto_login_kabu.py`自体を「毎回いったん強制終了してから起動し直す」方式に
変更したが、それに加えて**取引が終わった夕方のうちに一度きちんと終了させておく**ことで、
日中の不安定な状態のまま一晩を越さないようにする（社長提案の運用）。

**絶対ルール**: このスクリプトはClaude/エージェントが実行しない（CLAUDE.md）。
社長がこのPC上でタスクスケジューラ経由、または手動で実行する。

使い方:
  python scripts/close_kabu.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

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
    env = _load_env(ENV_PATH)
    exe_path = env.get("KABU_STATION_EXE_PATH") or ""
    if not exe_path:
        print(f"KABU_STATION_EXE_PATH が {ENV_PATH} に設定されていません。")
        return 1

    exe_name = Path(exe_path).name
    result = subprocess.run(
        ["taskkill", "/IM", exe_name, "/F"],
        capture_output=True, text=True, timeout=10,
    )
    if result.returncode == 0:
        print(f"kabuステーション（{exe_name}）を終了しました。")
    else:
        # すでに起動していない場合もここに来る（正常なケース）
        print(f"kabuステーション（{exe_name}）は起動していなかったか、終了に失敗しました: {result.stdout.strip()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
