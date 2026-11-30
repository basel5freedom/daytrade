#!/usr/bin/env python3
"""
kabuステーション 自動ログインスクリプト

【前提条件】
本スクリプトの実行には、以下の外部ライブラリのインストールが必須です。
事前にコマンドプロンプト等でインストールを行ってください。
  > pip install pywinauto
"""
from __future__ import annotations

import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pyautogui

sys.path.append(str(Path(__file__).resolve().parent.parent))

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"

KABU_WINDOW_TITLE_RE = "^ログイン$"

STARTUP_WAIT_SEC = 12
SCREEN_TRANSITION_WAIT_SEC = 3
MAX_LOGIN_ATTEMPTS = 2
API_READY_WAIT_SEC = 300
API_READY_POLL_INTERVAL_SEC = 15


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


def _kill_kabu(exe_path: str) -> None:
    """既存のkabuステーションプロセスを強制終了する。起動前に必ず呼び、状態を毎回リセットする。"""
    exe_name = Path(exe_path).name
    subprocess.run(
        ["taskkill", "/IM", exe_name, "/F"],
        capture_output=True, text=True, timeout=10,
    )
    time.sleep(2)


def _reattach_session_to_console() -> None:
    """RDP接続が切断されている場合、自分のセッションをコンソールに付け替える（2026-09-21〜）。"""
    import os

    username = os.environ.get("USERNAME", "")
    if not username:
        print("[reattach] USERNAME が取得できませんでした。スキップします。")
        return
    try:
        result = subprocess.run(
            ["query", "user"], capture_output=True, text=True, timeout=10,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[reattach] query user に失敗しました（無視して続行）: {exc}")
        return

    session_id = None
    for line in result.stdout.splitlines()[1:]:
        if username.lower() not in line.lower():
            continue
        tokens = line.replace(">", "").split()
        for tok in tokens[1:]:
            if tok.isdigit():
                session_id = tok
                break
        break

    if not session_id:
        print("[reattach] 自分のセッションIDが見つかりませんでした（無視して続行）。")
        return

    print(f"[reattach] セッション{session_id}をコンソールに付け替えます...")
    try:
        subprocess.run(
            [r"C:\Windows\System32\tscon.exe", session_id, "/dest:console"],
            capture_output=True, text=True, timeout=15,
        )
        time.sleep(2)  # 付け替え直後は画面が安定するまで少し待つ
    except Exception as exc:  # noqa: BLE001
        print(f"[reattach] tsconに失敗しました（管理者権限で実行しているか確認。無視して続行）: {exc}")


def _find_login_window(timeout: float = 3.0):
    """visible_only=True で探すことで、隠れた重複ウィンドウによる曖昧一致エラーを避ける。"""
    from pywinauto import Desktop

    deadline = time.time() + timeout
    while True:
        try:
            wins = Desktop(backend="uia").windows(title_re=KABU_WINDOW_TITLE_RE, visible_only=True)
        except Exception:  # noqa: BLE001
            wins = []
        if wins:
            return wins[0]
        if time.time() > deadline:
            return None
        time.sleep(1)


def _find_passkey_login_element(main_win):
    try:
        elem = main_win.child_window(title_re=".*パスキー.*")
        elem.wait("exists visible", timeout=3)
        return elem
    except Exception:  # noqa: BLE001
        return None


def _do_login_flow(exe_path: str, kabu_pin: str) -> bool:
    """kabuステーションの起動〜パスキー・PIN入力までを1回実行する。

    成功したように見えても、戻り値はUI操作が最後まで実行できたかどうかの確認でしかない
    （実際にAPIが応答可能になったかは呼び出し側が別途確認すること）。
    """
    from pywinauto import Application, Desktop
    from pywinauto.keyboard import send_keys

    print("[1/4] セッションをコンソールに付け替えます（RDP切断中でも動くように）...")
    _reattach_session_to_console()

    print("[2/4] 既存のkabuステーションを終了してから起動します...")
    _kill_kabu(exe_path)
    subprocess.Popen([exe_path])
    time.sleep(STARTUP_WAIT_SEC)

    print("[3/4] ログイン画面に接続します...")
    login_win = _find_login_window(timeout=30)
    if login_win is None:
        print("「ログイン」ウィンドウが見つかりませんでした。起動に失敗した可能性があります。")
        return False
    app = Application(backend="uia").connect(handle=login_win.handle)
    main_win = app.window(handle=login_win.handle)
    main_win.set_focus()
    time.sleep(0.5)

    print("[4/4] 「パスキーでログイン」を選択します...")
    passkey_elem = _find_passkey_login_element(main_win)
    if passkey_elem is not None:
        passkey_elem.click_input()
    else:
        print("  UIA上で「パスキーでログイン」要素が見つかりなかったため、Tab操作でフォールバックします。")
        send_keys("{TAB}{TAB}{ENTER}", pause=0.1)

    time.sleep(SCREEN_TRANSITION_WAIT_SEC)

    print("Windows Hello (PIN) の入力処理を実行します...")
    if not kabu_pin:
        print("警告: .env に KABU_PIN が設定されていないため、PINの自動入力をスキップしました。")
        return True

    try:
        print("「Windows セキュリティ」ウィンドウを待機中...")
        sec_win = None
        deadline = time.time() + 6.0
        while time.time() < deadline:
            try:
                wins = Desktop(backend="uia").windows(title="Windows セキュリティ", visible_only=True)
                if wins:
                    sec_win = wins[0]
                    break
            except Exception:
                pass
            time.sleep(0.5)

        if sec_win:
            sec_win.set_focus()
            time.sleep(0.5)
            send_keys(kabu_pin, pause=0.1)
            time.sleep(0.5)
            send_keys("{ENTER}", pause=0.1)
            print("Windows セキュリティ経由でPINの入力を完了しました。")
        else:
            print("「Windows セキュリティ」ウィンドウが見つからなかったため、pyautoguiでフォールバック実行します。")
            time.sleep(1.0)
            pyautogui.write(kabu_pin, interval=0.1)
            pyautogui.press("enter")
    except Exception as e:
        print(f"PIN入力処理中にエラーが発生しました: {e}")

    return True


def _wait_for_api_ready(api_password: str, timeout_sec: float) -> bool:
    """ログインUI操作の完了後、kabuステーションAPI(本番・ポート18080)が実際に
    `GET /token`に応答するまで待つ。

    ログイン自動化のログには「正常に完了」と記録されていても、kabuステーションの
    プロセス自体は生きたままAPIサーバーだけが応答しない状態があり得ることが分かっている
    （原因未特定）。ログインUI操作の成功＝API正常稼働とは限らないため、ここで実際に
    トークン取得を試みて確認する。
    """
    from common.kabu_client import KabuClient

    client = KabuClient(api_password=api_password, paper=False)
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            client.get_token()
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"  APIの応答を待っています...（{exc}）")
            time.sleep(API_READY_POLL_INTERVAL_SEC)
    return False


def main() -> int:
    try:
        import pywinauto  # noqa: F401
    except ImportError:
        print("pywinautoが入っていません。 pip install pywinauto を実行してください。")
        return 1

    env = _load_env(ENV_PATH)
    exe_path = env.get("KABU_STATION_EXE_PATH") or ""
    kabu_pin = env.get("KABU_PIN") or ""
    api_password = env.get("KABU_API_PASSWORD") or ""

    if not exe_path:
        print(f"KABU_STATION_EXE_PATH が {ENV_PATH} に設定されていないため中断します。")
        return 1
    if not Path(exe_path).exists():
        print(f"kabuステーションの実行ファイルが見つかりません: {exe_path}")
        return 1

    started_at = datetime.now()
    print(f"=== 実行開始: {started_at.strftime('%Y-%m-%d %H:%M:%S')} ===")

    if not api_password:
        print("警告: .env に KABU_API_PASSWORD が設定されていないため、"
              "ログイン後のAPI応答確認をスキップします（1回だけログイン処理を行います）。")
        return 0 if _do_login_flow(exe_path, kabu_pin) else 1

    for attempt in range(1, MAX_LOGIN_ATTEMPTS + 1):
        print(f"=== ログイン試行 {attempt}/{MAX_LOGIN_ATTEMPTS} ===")
        if not _do_login_flow(exe_path, kabu_pin):
            continue

        print(f"kabuステーションAPIが応答可能になるまで待ちます（最大{API_READY_WAIT_SEC}秒）...")
        if _wait_for_api_ready(api_password, API_READY_WAIT_SEC):
            print("kabuステーションAPIの応答を確認しました。ログイン完了。")
            return 0

        print("kabuステーションAPIが応答しませんでした。")
        if attempt < MAX_LOGIN_ATTEMPTS:
            print("kabuステーションを再起動してログインをやり直します...")

    print(f"{MAX_LOGIN_ATTEMPTS}回試行しましたが、kabuステーションAPIの応答を確認できませんでした。"
          "手動での確認・再起動が必要です。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())