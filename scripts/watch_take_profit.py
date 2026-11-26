#!/usr/bin/env python3
"""保有中の信用建玉に対して、利確（指値）をAPIで自動実行する監視スクリプト。

**2026-09-17〜: `--yes`を指定すると確認プロンプトをスキップできる。**
`run_live_once.py`が買い注文＋損切り発注に成功した直後、このスクリプトを
`--yes`付きでバックグラウンドプロセスとして自動起動する（無人運用）。
`--yes`を指定しなければ従来通り確認プロンプト付きで、社長が対話的に起動することもできる。
Claude/エージェントはこのスクリプトを実行しない（CLAUDE.md絶対ルール）。

## 背景（2026-09-16）
kabuステーションAPIは**同一建玉に対して複数の返済注文を同時に出すことができない**
（kabu.com公式GitHub Issue #1362）。そのため、既存の損切り（逆指値）の予約注文が生きている間は、
同じ建玉に利確の指値注文を追加でAPIから出すことができない（Code:1009001で拒否される）。

このスクリプトは、価格を定期的にポーリングし、**利確ラインに到達した瞬間だけ**
①既存の損切り予約注文をキャンセル → ②利確の指値注文を送信、という2段階を自動で行う
「ソフトウェアOCO」を実装する。

## 2026-09-24追加: 損切りが先に執行された場合の検知・記録
このスクリプトは利確ラインの到達だけを監視していたため、**先に損切りの逆指値が執行された場合**
（5537 ＡｌｂａＬｉｎｋ、2026-09-24の実例）、建玉が無くなったことに気づかないまま無意味に
`--end-time`まで株価を延々ポーリングし続け、しかも損切りの実際の約定結果（約定単価・損益）が
daytrade_trades（ダッシュボード）に一切記録されないという問題があった（`pnl_jpy`が入らないため
ダッシュボードの実績集計に反映されない）。
この日から、ポーリングの毎ループで先に `/positions` を確認し、建玉が消えていたら
`/orders` の明細（`Details`のRecType=8=約定）から実際の約定単価・数量を取得し、
概算損益(`pnl_jpy`)付きでdaytrade_tradesに記録してから即座に終了するよう変更した。

## 2026-09-25追加: 通常の利確（指値到達）でも同じ問題があった
上記の修正は「損切りが先に執行された」ケースのみを見ており、**本来の想定どおり利確ラインに
到達して指値売りを送信した場合**は、指値の約定価格が分からないまま`take_profit_placed`
（発注しただけ、`pnl_jpy`なし）で記録されていたため、こちらも同じくダッシュボードに反映
されない問題が残っていた（4440 ヴィッツの実例、2026-09-25）。利確の指値送信後も
`/orders`をポーリングして実際の約定単価を取得し、`pnl_jpy`付き（status=`take_profit_executed`）
で記録するよう修正した。

## 2026-09-28追加: 1つの銘柄が複数の建玉に分かれるケースへの対応
1回の成行注文が複数の建玉（`ExecutionID`が別々）に分かれて約定することがあると判明
（予算額改訂で200株の注文が発生するようになった初日に、100株×2の建玉に分かれる実例が発生）。
このスクリプトは元々「同一銘柄の建玉が複数見つかったら未対応としてエラー終了する」実装だった
ため、この日は利確監視が一切機能しなかった（起動直後にエラーで終了）。同一銘柄の建玉を
全件集約し、合計株数・加重平均の建値を計算した上で、利確送信時も全建玉ぶんの`{HoldID, Qty}`を
`ClosePositions`にまとめた1本の注文で送るように修正した。

あわせて、この日の実例では建玉が複数に分かれた結果、損切りの逆指値注文も2本（自動発注分＋
社長が手動で追加設定した分）に分かれていたため、`--stop-order-id`を複数指定できるように変更した
（`nargs="+"`）。利確到達時は指定された全ての損切り注文をキャンセルしてから、まとめた
`ClosePositions`で1本の利確注文を送る。**1つの銘柄に対してこのスクリプトを複数プロセス同時に
起動しないこと**（合計数量を1プロセスでまとめて管理する設計のため、複数起動すると同じ建玉を
取り合って競合する）。

## 安全設計のポイント
- 損切りの逆指値注文は、このスクリプトを起動するまでは何もせず、そのままkabuステーション側の
  予約注文として生き続ける（このスクリプトが落ちていても、クラッシュしても、損切りは効く）
- このスクリプトが介入するのは、利確ラインに到達したその瞬間の「キャンセル→指値発注」の
  数百ミリ秒〜数秒だけ。その間だけ損切りの保護が一時的に外れる点は理解した上で使うこと
- Ctrl+Cでいつでも中断できる。中断しても損切りの逆指値はキャンセルされない（そのまま有効）

## このスクリプトがすること
1. 起動時に /positions から該当建玉を確認し、内容を表示して確認プロンプトを出す
2. yと答えたら、`--poll-seconds`間隔で株価を監視する
3. 株価が利確ライン以上になったら、既存の損切り注文（`--stop-order-id`）をキャンセルし、
   利確の指値注文を送信する
4. 結果を daytrade_trades（mode=live）に記録して終了する
5. `--end-time`（デフォルト11:10、前場引け11:15の少し前）を過ぎても到達しなければ、
   何もせず終了する（それ以降は手動で判断すること）

前提:
  - kabuステーションが起動・ログイン済み、APIが有効
  - .env に KABU_API_PASSWORD（本番用）を設定済み
  - 対象の建玉と、その建玉に対する損切りの逆指値注文（OrderId）がすでに存在すること

使い方:
  python scripts/watch_take_profit.py --symbol 6779 --take-profit-price 3202 \\
      --stop-order-id 20260916A02N36782011

  複数建玉で損切りの逆指値注文が分かれている場合は、スペース区切りで複数指定できる
  （2026-09-28〜。1つの銘柄に対してこのスクリプトを複数同時に起動しないこと。
  合計数量を1プロセスでまとめて管理する設計のため、複数起動すると競合する）:
  python scripts/watch_take_profit.py --symbol 6925 --take-profit-price 4276 \\
      --stop-order-id 20260928A02N48953498 20260928A02NXXXXXXXX
"""
from __future__ import annotations

import argparse
import sys
import time as time_module
from datetime import date, datetime, time as dt_time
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
FRONT_ORDER_TYPE_LIMIT = 20
FILL_WAIT_ATTEMPTS = 10
FILL_WAIT_INTERVAL_SEC = 2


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


def _parse_hhmm(s: str) -> dt_time:
    h, m = s.split(":")
    return dt_time(int(h), int(m))


def _find_execution(client: KabuClient, order_ids: list[str]) -> tuple[float, int] | None:
    """指定した注文ID群のうち約定済みのものがあれば (加重平均約定単価, 合計約定数量) を返す。

    複数建玉で損切りの逆指値が別々の注文に分かれている場合（2026-09-28〜）、
    どれか1つでも約定していれば、その分をまとめて返す。1件も約定していなければNone。

    kabuステーションAPIの GET /orders は各注文の明細を Details 配列で返し、その中で
    RecType=8 が「約定」を表す（公式Goクライアント go-kabusapi の OrderDetail 定義で確認）。
    """
    order_id_set = {str(oid) for oid in order_ids}
    orders = client.get_orders(product=2)
    fills = []
    for o in orders:
        if str(o.get("ID")) not in order_id_set:
            continue
        fills.extend(d for d in (o.get("Details") or []) if int(d.get("RecType", 0)) == 8)
    if not fills:
        return None
    total_qty = sum(int(float(d.get("Qty", 0))) for d in fills)
    if total_qty <= 0:
        return None
    total_value = sum(float(d.get("Price", 0)) * float(d.get("Qty", 0)) for d in fills)
    return total_value / total_qty, total_qty


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--symbol", required=True, help="銘柄コード（例: 6779）")
    ap.add_argument("--take-profit-price", required=True, type=float, help="この価格以上になったら利確の指値を送る")
    ap.add_argument("--stop-order-id", required=True, nargs="+",
                     help="キャンセル対象の損切り逆指値注文のOrderId。複数建玉で損切り注文が"
                          "分かれている場合はスペース区切りで複数指定できる（2026-09-28〜）")
    ap.add_argument("--poll-seconds", type=int, default=15, help="価格を確認する間隔（秒）")
    ap.add_argument("--end-time", default="11:10", help="この時刻を過ぎたら監視を打ち切る（HH:MM、前場引け11:15より前を推奨）")
    ap.add_argument("--yes", "-y", action="store_true",
                     help="確認プロンプトをスキップする（run_live_once.pyからの自動起動用。2026-09-17〜）")
    args = ap.parse_args()

    end_time = _parse_hhmm(args.end_time)
    stop_order_ids = args.stop_order_id
    stop_order_ids_display = "、".join(stop_order_ids)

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
        print(f"銘柄 {args.symbol} の信用建玉が見つかりませんでした。")
        return 1

    # 1回の注文が複数の建玉（ExecutionIDが別々）に分かれて約定することがある
    # （2026-09-28判明。200株の注文が100株×2の建玉になった実例）。合算して扱う。
    exchange = int(matches[0].get("Exchange", 1))
    margin_trade_type = int(matches[0].get("MarginTradeType", 3))
    name = matches[0].get("SymbolName", "")
    close_positions = []
    leaves_qty = 0
    weighted_price_sum = 0.0
    for p in matches:
        qty = int(float(p.get("LeavesQty", p.get("Qty", 0))))
        hold_id = p.get("ExecutionID")
        if qty <= 0 or not hold_id:
            continue
        close_positions.append({"HoldID": hold_id, "Qty": qty})
        leaves_qty += qty
        weighted_price_sum += float(p.get("Price", 0)) * qty

    if leaves_qty <= 0 or not close_positions:
        print(f"有効な建玉（残数量>0かつ建玉IDあり）が見つかりませんでした。"
              f"すでに決済済みの可能性があります: {matches}")
        return 1

    entry_price = weighted_price_sum / leaves_qty

    if len(close_positions) > 1:
        print(f"\n対象建玉: {args.symbol} {name} / 合計数量: {leaves_qty}株 / "
              f"建値(加重平均): {entry_price:.1f}円 / Exchange: {exchange} / "
              f"複数建玉に分かれています（{len(close_positions)}件）: {close_positions}")
    else:
        print(f"\n対象建玉: {args.symbol} {name} / 数量: {leaves_qty}株 / 建値: {entry_price}円 / "
              f"Exchange: {exchange} / 建玉ID: {close_positions[0]['HoldID']}")
    print(f"\nこのスクリプトが行うこと:")
    print(f"  1. {args.poll_seconds}秒ごとに株価を確認する（{datetime.now().strftime('%H:%M')}〜{args.end_time}）")
    print(f"  2. 株価が {args.take_profit_price}円以上になったら:")
    print(f"     a. 損切りの逆指値注文（OrderId: {stop_order_ids_display}）をキャンセル")
    print(f"     b. 利確の売り指値 {args.take_profit_price}円 を送信（{leaves_qty}株）")
    print("  ※ a〜bの間（数百ミリ秒〜数秒）は、損切りの保護が一時的に外れます。")
    print("  ※ Ctrl+Cでいつでも中断できます。中断しても損切りの逆指値はそのまま有効です。")
    if not args.yes:
        answer = input("\nこの内容で監視を開始しますか？ [y/N]: ").strip().lower()
        if answer != "y":
            print("中断しました（監視を開始していません）。")
            return 0
    else:
        print("\n--yes指定のため確認をスキップして監視を開始します。")

    print(f"\n監視を開始します（{args.end_time}まで、{args.poll_seconds}秒間隔）。Ctrl+Cで中断できます。")
    stop_orders_cancelled = False
    try:
        while datetime.now().time() < end_time:
            try:
                still_positions = client.get_positions(product=2)
            except Exception as exc:  # noqa: BLE001
                print(f"  建玉確認に失敗しました（次回リトライ）: {exc}")
                time_module.sleep(args.poll_seconds)
                continue

            still_open = any(
                str(p.get("Symbol")) == str(args.symbol)
                and int(float(p.get("LeavesQty", p.get("Qty", 0)))) > 0
                for p in still_positions
            )
            if not still_open:
                now_str = datetime.now().strftime("%H:%M:%S")
                print(f"\n  [{now_str}] 建玉が無くなっているのを検知しました。"
                      f"損切りの逆指値（{stop_order_ids_display}）が先に執行されたとみられます。")
                fill = _find_execution(client, stop_order_ids)
                if fill:
                    exec_price, exec_qty = fill
                    pnl_jpy = (exec_price - float(entry_price)) * exec_qty if entry_price else None
                    pnl_text = f"（概算損益 {pnl_jpy:+,.0f}円）" if pnl_jpy is not None else ""
                    print(f"  約定確認: 単価{exec_price}円 / 数量{exec_qty}株{pnl_text}")
                    db.insert_trade_log({
                        "trade_date": str(date.today()), "ticker": args.symbol, "name": name, "side": "sell",
                        "order_type": "逆指値", "price": exec_price, "shares": exec_qty,
                        "status": "stop_executed", "mode": "live", "pnl_jpy": pnl_jpy,
                        "note": f"損切りの逆指値（OrderId {stop_order_ids_display}）が利確監視中にkabuステーション"
                                f"側で自動執行されたのを検知して記録。建値{entry_price}円。",
                    })
                else:
                    print("  注文明細から約定価格を特定できませんでした。kabuステーションの画面で確認し、"
                          "daytrade_tradesのpnl_jpyを手動で入力してください。")
                    db.insert_trade_log({
                        "trade_date": str(date.today()), "ticker": args.symbol, "name": name, "side": "sell",
                        "order_type": "逆指値", "status": "stop_executed_unknown_price", "mode": "live",
                        "note": f"建玉消失を検知（損切り{stop_order_ids_display}の執行とみられる）が、"
                                "約定価格をAPIから特定できず。kabuステーション画面で確認しpnl_jpyを手動記録要。",
                    })
                print("\n利確監視を終了します（損切りで決済済みのため、これ以上の監視は不要です）。")
                return 0

            try:
                board = client.get_board(args.symbol, exchange=1)
                current_price = board.get("CurrentPrice")
            except Exception as exc:  # noqa: BLE001
                print(f"  価格取得に失敗しました（次回リトライ）: {exc}")
                time_module.sleep(args.poll_seconds)
                continue

            now_str = datetime.now().strftime("%H:%M:%S")
            if current_price is None:
                print(f"  [{now_str}] 現在値が取得できませんでした。")
                time_module.sleep(args.poll_seconds)
                continue

            print(f"  [{now_str}] 現在値: {current_price}円（利確ライン: {args.take_profit_price}円）")
            if float(current_price) >= args.take_profit_price:
                print(f"\n利確ラインに到達しました（{current_price}円）。")

                # 2026-10-28判明: キャンセル成功後に利確発注が失敗すると、次のループで同じ
                # 注文を再キャンセルしようとして「既に取消済み」エラーになり、それを失敗として
                # continueし続けるため利確発注まで一度も到達できない無限ループに陥った（219A実例）。
                # キャンセル済みかどうかをプロセス内で記憶し、済んでいれば再キャンセルしない。
                if not stop_orders_cancelled:
                    print(f"損切りの逆指値注文（{stop_order_ids_display}）をキャンセルします...")
                    try:
                        for oid in stop_order_ids:
                            try:
                                cancel_result = client.cancel_order(order_id=oid)
                                print(f"  {oid} キャンセル結果: {cancel_result}")
                            except Exception as exc:  # noqa: BLE001
                                if "\"Code\":47" in str(exc):
                                    # 既に取消済み＝目的（キャンセル）はすでに達成されている。成功扱い。
                                    print(f"  {oid} は既に取消済みでした（問題なし）。")
                                    continue
                                raise
                        stop_orders_cancelled = True
                        # kabu側で建玉のロック解除が反映されるまでの一瞬のズレが原因と見られる
                        # トリガチェックエラー（400, Code:4002004）が直後の発注で出た実例があるため、
                        # 発注前に少し待つ（2026-10-28追加）。
                        time_module.sleep(2)
                    except Exception as exc:  # noqa: BLE001
                        print(f"  損切り注文のキャンセルに失敗しました（{exc}）。次のループで再試行します。")
                        time_module.sleep(args.poll_seconds)
                        continue

                try:
                    print(f"利確の売り指値 {args.take_profit_price}円 を送信します...")
                    result = client.send_margin_close_order(
                        symbol=args.symbol, exchange=exchange, side=SIDE_SELL, qty=leaves_qty,
                        close_positions=close_positions, margin_trade_type=margin_trade_type,
                        front_order_type=FRONT_ORDER_TYPE_LIMIT, price=args.take_profit_price,
                    )
                    print(f"  発注結果: {result}")
                except Exception as exc:  # noqa: BLE001
                    # 価格チェックと発注の間に損切りが先に執行された（極めて稀な競合）等が原因の可能性。
                    # 次のループの冒頭で建玉確認を行い、無くなっていれば通常の検知ロジックで記録される。
                    # 損切りは既にキャンセル済み（stop_orders_cancelled=True）なので、次のループでは
                    # 再キャンセルせずこの発注だけを再試行する。
                    print(f"  利確発注に失敗しました（{exc}）。損切りは既にキャンセル済みのため"
                          "この銘柄は無防備な状態です。次のループで建玉状況を確認し発注を再試行します。")
                    time_module.sleep(args.poll_seconds)
                    continue

                take_profit_order_id = result.get("OrderId")
                fill = None
                if take_profit_order_id:
                    print("  約定価格の確定を待ちます...")
                    for _ in range(FILL_WAIT_ATTEMPTS):
                        time_module.sleep(FILL_WAIT_INTERVAL_SEC)
                        try:
                            fill = _find_execution(client, [take_profit_order_id])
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
                        "trade_date": str(date.today()), "ticker": args.symbol, "name": name, "side": "sell",
                        "order_type": "指値", "price": exec_price, "shares": exec_qty,
                        "status": "take_profit_executed", "mode": "live", "pnl_jpy": pnl_jpy,
                        "note": f"利確の指値をAPIで発注（建値{entry_price}円、指値{args.take_profit_price}円）。"
                                f"損切り逆指値{stop_order_ids_display}をキャンセル後に送信。注文結果: {result}",
                    })
                else:
                    print("  約定価格を自動確認できませんでした。kabuステーションの画面で確認し、"
                          "daytrade_tradesのprice/pnl_jpyを手動で入力してください。")
                    db.insert_trade_log({
                        "trade_date": str(date.today()), "ticker": args.symbol, "name": name, "side": "sell",
                        "order_type": "指値", "price": args.take_profit_price, "shares": leaves_qty,
                        "status": "take_profit_placed", "mode": "live",
                        "note": f"利確の指値をAPIで発注（建値{entry_price}円）。損切り逆指値"
                                f"{stop_order_ids_display}をキャンセル後に送信。注文結果: {result}。"
                                "約定価格は自動取得できず（kabuステーション画面で確認・pnl_jpyの手動記録が必要）。",
                    })
                print("\nkabuステーションの画面で、注文が意図通り登録されているか確認してください。")
                return 0

            time_module.sleep(args.poll_seconds)

        print(f"\n{args.end_time}を過ぎたため監視を終了します。利確ラインには到達しませんでした。")
        print("損切りの逆指値注文はキャンセルしていません（そのまま有効です）。")
        print("前場引け（11:15）が近い場合は、kabuステーションの画面で手動対応を検討してください。")
        return 0
    except KeyboardInterrupt:
        print("\n\n中断しました。損切りの逆指値注文はキャンセルしていません（そのまま有効です）。")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
