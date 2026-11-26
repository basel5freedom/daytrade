#!/usr/bin/env python3
"""kabuステーションのログイン画面のUI構造を調べる診断用スクリプト（社長が実行）。

WebView2（Chromium埋め込み）を使った画面はUIAでの見え方が特殊なことが多く、
auto_login_kabu.py がボタンを正しく見つけられているか確認するために使う。

使い方:
    python scripts/dump_kabu_ui.py

出力は同じフォルダの kabu_ui_dump.txt に保存される。実行後、
「パスキー」を含む行を探して、その周辺（コントロールの種類・階層）を
Claudeに共有してください。
"""
from __future__ import annotations

import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

OUT_PATH = Path(__file__).with_name("kabu_ui_dump.txt")


def main() -> int:
    from pywinauto import Application, Desktop

    wins = Desktop(backend="uia").windows(title_re="^ログイン$", visible_only=True)
    if not wins:
        print("「ログイン」ウィンドウが見つかりませんでした。kabuステーションを起動してから実行してください。")
        return 1

    win = wins[0]
    app = Application(backend="uia").connect(handle=win.handle)
    dlg = app.window(handle=win.handle)

    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            dlg.print_control_identifiers()
        except Exception as exc:  # noqa: BLE001
            print(f"print_control_identifiers()でエラー: {exc}")

    text = buf.getvalue()
    OUT_PATH.write_text(text, encoding="utf-8")
    print(f"保存しました: {OUT_PATH}")

    print("\n--- 'パスキー' を含む行 ---")
    hit = False
    for line in text.splitlines():
        if "パスキー" in line:
            hit = True
            print(line)
    if not hit:
        print("（'パスキー' を含む行は見つかりませんでした。WebView2内のテキストがUIAツリーに")
        print(" 出てきていない可能性があります。kabu_ui_dump.txt の中身を見て、")
        print(" 右側のログインパネルに相当するコントロール階層をClaudeに共有してください）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
