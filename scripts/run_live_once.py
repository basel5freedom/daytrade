#!/usr/bin/env python3
"""本番環境で、複数銘柄の買い→損切り逆指値の自動設定→利確監視の起動までを無人で行うスクリプト。

**2026-09-17〜: 社長の承認により、買い注文の`[y/N]`確認プロンプトを廃止し、
タスクスケジューラから無人実行できる設計に変更した。**
**同日、候補を1件のフォールバック用ではなく、上位`daytrade_settings.max_positions`件を独立に
評価し、条件に合うものは全部買う設計に変更した（最大でその件数だけ同時に建玉を持つ）。**
**2026-09-18判明・修正: 初回実装では`max_positions`を読まず`MAX_CANDIDATES_TO_TRY`（5）を
直接使っていたため、設定が1件でも実際には5件まで評価・購入されるバグがあった
（同日、購入件数=1の設定で2件買われる事象が発生）。settings["max_positions"]を読み、
`MAX_CANDIDATES_TO_TRY`は「設定がいくつでもこれを超えない」という安全弁の絶対上限に変更した。**
**2026-09-27変更: 候補プールを常に上位`MAX_CANDIDATES_TO_TRY`（5）件取得するように変更し、
上位が見送り／発注失敗でも、購入件数の上限（`max_positions`）に達するまで下位の候補を
追加で評価するようにした（例: 上限2件で1位・2位が見送りなら3位・4位を評価して購入する）。
購入件数の上限に達した時点でそれ以降の候補は評価しない。**
**同日、設定画面に「決済セッション（前場/後場）」を再導入し、`watch_take_profit.py`起動時の
`--end-time`をこの設定から決定するように変更した（前場=11:10、後場=15:10）。ただし
`force_close_all.py`自体はタスクスケジューラの起動時刻でしか動かないため、この設定と
タスクスケジューラの③強制決済タスクの起動時刻は社長が手動で一致させる必要がある。**
**2026-09-28判明・修正: 1回の成行注文が複数の建玉（`ExecutionID`が別々）に分かれて約定する
ことがあると判明（予算額改訂で200株の注文が発生するようになった初日に、100株×2の建玉に
分かれる実例が発生。片方の100株にしか損切り逆指値が設定されず、無防備な建玉が残った）。
`_wait_for_positions()`が同一銘柄の建玉を全件集約し、合計株数が注文株数に達するまで待つように
変更。損切りの逆指値も、全建玉ぶんの`{HoldID, Qty}`を`ClosePositions`にまとめた1本の注文で
発注するように修正した（`common/kabu_client.py`の`send_margin_stop_order()`/
`send_margin_close_order()`に`close_positions`引数を追加）。**
Claude/エージェントはこのスクリプトを実行しない（docs/decisions/0005）。

## ⚠️ 既知のリスク（社長が承知の上で無人化を承認・2026-09-17）
- 決算発表日・デイトレ対象銘柄かどうかは自動チェックしていない（社長がkabuステーションの画面を
  定期的に見ている前提）
- `budget_per_position_jpy`は**1銘柄あたり**の予算。複数件買えた場合、資金拘束額はその件数倍になる
  （例: 100万円設定で5件買えたら最大500万円）
- 「1日の最大発注回数」「1日/週の最大損失額」等のキルスイッチ系の設定は、実装コストと現状の
  設計（購入件数少数・損切り5%で損失が自然に頭打ち）を踏まえ、恒久的に実装しない方針とし、
  設定画面自体から撤去済み（2026-09-27、`trade/guardrails.md`参照）

## このスクリプトがすること
1. daytrade_settingsの「市場フィルタ」に沿って、stock-appの本日のおすすめ上位
   `MAX_CANDIDATES_TO_TRY`（5）件までを候補プールとして読む
2. 1位から順に、購入件数の上限（`max_positions`）に達するまで、各候補を**独立に**評価する:
   a. common/strategy_logic.decide_entry() で予算・ギャップの購入条件を満たすか判断
   b. 満たしていれば実際に成行の信用新規買いを送信してみる（APIエラー・拒否されないか）
   どちらかで引っかかった候補はスキップし、**購入件数の上限に達していなければ**次の順位を
   評価する（他の候補の当落には影響しない）。購入件数の上限ぶん買えたら、それ以降の候補は
   評価せず終了する
3. 買い注文が成功した候補ごとに、/positions から建玉IDを取得し、**確認なしで**損切りの逆指値
   （decision.stop_loss_price）を自動発注する
4. 利確監視スクリプト（`watch_take_profit.py`）を、買えた銘柄ごとにバックグラウンドプロセスとして
   自動起動する（decision.take_profit_priceを利確ラインに、いま設定した損切り注文のOrderIdを渡す）
5. 結果をdaytrade_trades（mode=live）に記録する

## このスクリプトがしないこと
- 11:15前引けの強制決済はしない。別のタスク（`scripts/force_close_all.py`、
  タスクスケジューラで11:10頃に実行）が全建玉をまとめて担当する

前提:
  - kabuステーションが起動・ログイン済み、APIが有効
  - .env に KABU_API_PASSWORD（本番用）を設定済み
  - daytrade_settings の mode が live、budget_per_position_jpy 等が確定済み
  - stock-appの「おすすめ数」が daytrade_settings の「購入件数の上限」以上

使い方:
  cd daytrade（クローンしたフォルダ名）
  python scripts/run_live_once.py
"""
from __future__ import annotations

import subprocess
import sys
import time as time_module
from datetime import date
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

import jpholiday  # noqa: E402

from common import db, strategy_logic  # noqa: E402
from common.kabu_client import KabuClient  # noqa: E402

try:  # Windows コンソールの文字化け対策
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
SIDE_BUY = "2"
SIDE_SELL = "1"
CASH_MARGIN_NEW = 2
CASH_MARGIN_CLOSE = 3
MARGIN_TRADE_TYPE_DAYTRADE = 3
FRONT_ORDER_TYPE_MARKET = 10
UNDER_OVER_BELOW = 1
# 信用新規のAPI発注は市場コード1(東証)だと Code:100368 で抑止される（2026-09-15判明）。
# 板情報の取得(get_board)は1のままでよいが、発注(sendorder)はSOR(9)か東証+(27)を使う。
EXCHANGE_SOR = 9
POSITION_WAIT_SEC = 30
POSITION_POLL_INTERVAL_SEC = 3
MAX_CANDIDATES_TO_TRY = 5  # 安全弁としての絶対上限（設定画面の「購入件数」がこれを超えていてもここでクランプする）
# 利確監視(watch_take_profit.py)の監視終了時刻。決済セッション（前場/後場）に応じて切り替える。
# タスクスケジューラ側の③強制決済タスクの起動時刻（前場11:10頃/後場15:10頃）と揃えること
# （2026-09-27〜。設定画面のヘルプにも同じ時刻を明記している）。
SESSION_END_TIME = {"前場": "11:10", "後場": "15:10"}
DEFAULT_SESSION_END_TIME = "11:10"
# 東証の休場日: 土日・祝日に加え、祝日法上は祝日でない年末年始（12/31-1/3）も休場（2026-09-24判明・追加）。
YEAR_END_HOLIDAYS = {(12, 31), (1, 1), (1, 2), (1, 3)}


def _is_market_holiday(d: date) -> bool:
    """東証が休場の日か判定する。

    2026-09-24判明: 「国民の休日」（2026-09-22）と「秋分の日」（2026-09-23）の2日連続で、
    本来休場のはずの日にkabuステーションのget_board()が古いキャッシュ値を返し、それを
    「始値が確定した」と誤認して実際に成行の買い注文を送信してしまうバグがあった
    （注文自体は「予約」のまま残り、社長が手動で取消して実害は防げた）。
    このスクリプトはそれまで「今日が休場日かどうか」を一切チェックしていなかったため、
    ここで明示的にチェックする。
    """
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


def _wait_for_open_price(client: KabuClient, ticker: str, wait_minutes: int) -> float | None:
    deadline = time_module.time() + wait_minutes * 60
    print(f"  始値の確定を待ちます（最大{wait_minutes}分）...")
    while time_module.time() < deadline:
        board = client.get_board(ticker, exchange=1)
        opening = board.get("OpeningPrice")
        if opening:
            print(f"    始値が確定しました: {opening}円")
            return float(opening)
        time_module.sleep(10)
    print("    待機時間内に始値が確定しませんでした。")
    return None


def _wait_for_positions(client: KabuClient, ticker: str, expected_qty: int) -> list[dict]:
    """買い注文の約定を待ち、/positions に反映された建玉情報（複数件のことがある）を返す。

    1回の注文が複数の建玉（ExecutionIDが別々）に分かれて約定することがあるため
    （2026-09-28判明。200株の注文が100株×2の建玉になった実例）、合計の残数量が
    注文株数(expected_qty)に達するまで待つ。タイムアウトしても、それまでに見つかった分は返す。
    """
    deadline = time_module.time() + POSITION_WAIT_SEC
    last_matches: list[dict] = []
    while time_module.time() < deadline:
        positions = client.get_positions(product=2)
        matches = [p for p in positions if str(p.get("Symbol")) == str(ticker)]
        if matches:
            last_matches = matches
            total_qty = sum(int(float(p.get("LeavesQty", p.get("Qty", 0)))) for p in matches)
            if total_qty >= expected_qty:
                return matches
        time_module.sleep(POSITION_POLL_INTERVAL_SEC)
    return last_matches


def _setup_stop_loss_and_watcher(
    client: KabuClient, today, ticker: str, name: str, d, end_time: str, bought_row_id: int | None,
    take_profit_pct: float, stop_loss_pct: float,
) -> None:
    """買い成功後の後処理: 建玉確認→損切り逆指値の自動発注→利確監視のバックグラウンド起動。"""
    print("\n  建玉情報の反映を待ちます...")
    positions = _wait_for_positions(client, ticker, d.shares)
    if not positions:
        print("  建玉が/positionsに反映されませんでした。kabuステーションの画面で確認し、"
              "手動で scripts/set_stop_loss.py を実行してください。")
        return

    exchange = int(positions[0].get("Exchange", EXCHANGE_SOR))
    close_positions = []
    leaves_qty = 0
    weighted_price_sum = 0.0
    for p in positions:
        qty = int(float(p.get("LeavesQty", p.get("Qty", 0))))
        hold_id = p.get("ExecutionID")
        if qty <= 0 or not hold_id:
            continue
        close_positions.append({"HoldID": hold_id, "Qty": qty})
        leaves_qty += qty
        weighted_price_sum += float(p.get("Price", 0)) * qty

    if not close_positions:
        print(f"  建玉ID（ExecutionID）が取得できませんでした: {positions}")
        return

    # 買い注文の記録は発注直後（見込み値=始値）で挿入済みなので、建玉確認できた実際の
    # 加重平均約定単価でdaytrade_tradesを更新しておく（2026-09-28〜。始値と実際の約定単価が
    # 意外とずれることがあり、チャート画面の購入価格の線がずれて見える原因になっていた）。
    actual_entry_price = weighted_price_sum / leaves_qty
    if bought_row_id is not None:
        try:
            db.update_trade_log(bought_row_id, {"price": actual_entry_price, "shares": leaves_qty})
        except Exception as exc:  # noqa: BLE001
            print(f"  ⚠️ daytrade_tradesの買い記録の更新に失敗しました（無視して続行）: {exc}")

    # 損切り・利確のライン自体も、発注前の見込み値（始値ベース）のまま使うと実際の
    # 約定単価からの%がずれる（2026-10-07判明。始値ベースの目標がそのまま注文に使われ、
    # 建値とずれた分だけ利確%が設定値より低くなっていた）。実際の加重平均約定単価で再計算する。
    take_profit_price, stop_loss_price = strategy_logic.compute_exit_prices(
        actual_entry_price, take_profit_pct, stop_loss_pct,
    )
    if take_profit_price != d.take_profit_price or stop_loss_price != d.stop_loss_price:
        print(f"  実際の約定単価（{actual_entry_price:.2f}円）に基づき利確・損切りラインを再計算: "
              f"利確 {d.take_profit_price}円→{take_profit_price}円 / "
              f"損切り {d.stop_loss_price}円→{stop_loss_price}円")
    d.take_profit_price = take_profit_price
    d.stop_loss_price = stop_loss_price

    if leaves_qty != d.shares:
        print(f"  ⚠️ 建玉の合計株数（{leaves_qty}株）が注文株数（{d.shares}株）と一致しません。"
              "kabuステーションの画面で必ず確認してください。")

    if len(close_positions) > 1:
        print(f"  建玉確認: {ticker} {name} / 合計{leaves_qty}株 / Exchange: {exchange} / "
              f"複数建玉に分かれています（{len(close_positions)}件）: {close_positions}")
    else:
        print(f"  建玉確認: {ticker} {name} / {leaves_qty}株 / Exchange: {exchange} / "
              f"建玉ID: {close_positions[0]['HoldID']}")

    print(f"\n  損切りの逆指値（{d.stop_loss_price}円）を自動発注します...")
    try:
        stop_result = client.send_margin_stop_order(
            symbol=ticker, exchange=exchange, side=SIDE_SELL, qty=leaves_qty,
            trigger_price=d.stop_loss_price, margin_trade_type=MARGIN_TRADE_TYPE_DAYTRADE,
            cash_margin=CASH_MARGIN_CLOSE, close_positions=close_positions, under_over=UNDER_OVER_BELOW,
        )
        print(f"  結果: {stop_result}")
        stop_order_id = stop_result.get("OrderId")
        db.insert_trade_log({
            "trade_date": str(today), "ticker": ticker, "name": name, "side": "sell",
            "order_type": "逆指値", "price": d.stop_loss_price, "shares": leaves_qty,
            "status": "stop_placed", "mode": "live",
            "note": f"買い直後に自動発注した損切り逆指値。注文結果: {stop_result}",
        })
    except Exception as exc:  # noqa: BLE001
        print(f"  損切り逆指値の発注に失敗しました: {exc}")
        print("  kabuステーションの画面で建玉を確認し、手動で scripts/set_stop_loss.py を実行してください。")
        return

    if not stop_order_id:
        print("  損切り注文のOrderIdが取得できなかったため、利確監視の自動起動を見送ります。"
              "手動で scripts/watch_take_profit.py を実行してください。")
        return

    print(f"\n  利確監視（{d.take_profit_price}円）をバックグラウンドで起動します...")
    watch_script = Path(__file__).resolve().parent / "watch_take_profit.py"
    log_dir = Path(__file__).resolve().parent.parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"watch_take_profit_{ticker}_{today}.log"
    try:
        log_file = open(log_path, "a", encoding="utf-8")
        subprocess.Popen(
            [sys.executable, str(watch_script),
             "--symbol", ticker, "--take-profit-price", str(d.take_profit_price),
             "--stop-order-id", stop_order_id, "--end-time", end_time, "--yes"],
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS,
            stdout=log_file, stderr=log_file,
        )
        print(f"  利確監視をバックグラウンドで起動しました（このウィンドウを閉じても動作を続けます）。"
              f"ログ: {log_path}")
    except Exception as exc:  # noqa: BLE001
        print(f"  利確監視の起動に失敗しました: {exc}")
        print("  手動で scripts/watch_take_profit.py を実行してください。")


def main() -> int:
    today = date.today()
    if _is_market_holiday(today):
        print(f"{today}（{'月火水木金土日'[today.weekday()]}曜）は東証休場日のため終了します。"
              "発注は一切行いません。")
        return 0

    env = _load_env(ENV_PATH)
    password = env.get("KABU_API_PASSWORD")
    if not password:
        print(f"KABU_API_PASSWORD が {ENV_PATH} に設定されていません。")
        return 1

    settings = db.get_settings()
    if settings.get("mode") != "live":
        print(f"設定画面のmodeが「{settings.get('mode')}」です。実際に発注するにはliveにしてください。")
        return 1

    session = settings.get("session") or "前場"
    watch_end_time = SESSION_END_TIME.get(session, DEFAULT_SESSION_END_TIME)
    print(f"決済セッション: {session}（利確監視の終了時刻: {watch_end_time}）")

    max_positions = settings.get("max_positions")
    if not max_positions:
        print("設定画面の「購入件数の上限」が未設定（0）です。終了します。")
        return 0
    max_positions = min(int(max_positions), MAX_CANDIDATES_TO_TRY)
    print(f"本日の購入件数の上限: {max_positions}件（設定画面の値。上限{MAX_CANDIDATES_TO_TRY}件でクランプ）")

    # 候補は購入件数の上限に関係なく、常に上位MAX_CANDIDATES_TO_TRY件まで取得する。
    # 上位が条件を満たさず見送りになっても、その分は「消化していない」ものとして扱い、
    # 下位の候補を追加で評価することで、最終的に購入件数の上限まで買えるようにする
    # （2026-09-27〜。例: 上限2件で1位・2位が見送りなら、3位・4位を評価して購入する）。
    candidates = db.get_today_recommendations(
        today, market_filter=settings["market_filter"], limit=MAX_CANDIDATES_TO_TRY,
    )
    if not candidates:
        print(f"{today} のおすすめがありません。終了します。")
        return 0

    client = KabuClient(api_password=password, paper=False)  # 本番。board読み取りは無害

    bought_count = 0
    for rank, c in enumerate(candidates, start=1):
        if bought_count >= max_positions:
            print(f"\n購入件数の上限（{max_positions}件）に達したため、{rank}位以降の評価は行いません。")
            break

        ticker, name, prev_close = c["ticker"], c.get("name"), float(c["prev_close"])
        print(f"\n{rank}位の候補: {ticker} {name}（前日終値 {prev_close}円）")

        open_price = _wait_for_open_price(client, ticker, int(settings["start_price_wait_minutes"]))
        d = strategy_logic.decide_entry(
            prev_close=prev_close,
            open_price=open_price,
            budget_jpy=float(settings["budget_per_position_jpy"]),
            max_gap_up_pct=float(settings["max_gap_up_pct"]),
            take_profit_pct=float(settings["take_profit_pct"]),
            stop_loss_pct=float(settings["stop_loss_pct"]),
            start_price_confirmed=open_price is not None,
        )
        print(f"  判断: {d.action} — {d.reason}")

        if d.action != "buy":
            db.insert_trade_log({
                "trade_date": str(today), "ticker": ticker, "name": name, "side": "buy",
                "order_type": "新規", "status": "skipped", "mode": "live",
                "note": f"{rank}位候補として検討→見送り（購入条件を満たさず）。{d.reason}",
            })
            continue

        # 購入条件は満たした。実際に注文を送ってみる（デイトレ対象外等でAPI拒否される可能性がある）
        print(f"\n{rank}位 {ticker} {name} で買い注文を送信します:")
        print(f"  株数: {d.shares} / 執行: 成行（本番・実資金）")
        print(f"  想定利確: {d.take_profit_price}円 / 想定損切り: {d.stop_loss_price}円")
        print("  ⚠️ 決算発表日・デイトレ対象銘柄の自動チェックは未実装（承知の上で無人発注）")
        try:
            result = client.send_margin_order(
                symbol=ticker, exchange=EXCHANGE_SOR, side=SIDE_BUY, qty=d.shares, price=0,
                margin_trade_type=MARGIN_TRADE_TYPE_DAYTRADE, cash_margin=CASH_MARGIN_NEW,
                front_order_type=FRONT_ORDER_TYPE_MARKET,
            )
            print(f"結果: {result}")
            bought_row = db.insert_trade_log({
                "trade_date": str(today), "ticker": ticker, "name": name, "side": "buy",
                "order_type": "新規", "price": d.entry_price, "shares": d.shares,
                "status": "bought", "mode": "live",
                "note": f"{rank}位候補で買い成功。利確目安{d.take_profit_price}円/"
                        f"損切り目安{d.stop_loss_price}円。注文結果: {result}"
                        "（price列は発注時点の想定値。建玉確認後に実際の約定単価で更新される）",
            })
            bought_row_id = bought_row.get("id") if bought_row else None
        except Exception as exc:  # noqa: BLE001
            print(f"発注失敗（{rank}位 {ticker}）: {exc}")
            db.insert_trade_log({
                "trade_date": str(today), "ticker": ticker, "name": name, "side": "buy",
                "order_type": "新規", "status": "rejected", "mode": "live",
                "note": f"{rank}位候補。購入条件は満たしたが発注時にAPIエラー: {exc}",
            })
            continue

        bought_count += 1
        _setup_stop_loss_and_watcher(
            client, today, ticker, name, d, watch_end_time, bought_row_id,
            take_profit_pct=float(settings["take_profit_pct"]), stop_loss_pct=float(settings["stop_loss_pct"]),
        )

    if bought_count == 0:
        print(f"\n候補{len(candidates)}件すべて見送り・発注エラーでした。本日は買いません。")
    else:
        print(f"\n合計{bought_count}件、買い→損切り自動発注まで完了しました。")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
