"""kabuステーションAPIのクライアント。

## 注意事項

- 検証用環境（paper=True・ポート18081）は、注文の送信自体は成功してもOrderIdがnullのままで
  `/orders`・`/positions`にも反映されない。検証用環境で確認できるのは「注文形式が正しいか」まで
  であり、実際の約定・建玉作成はシミュレートされない
- 検証用環境の`get_board()`は全項目nullを返す（市場データが検証環境にミラーされていないため）。
  価格データが必要な処理は、本番（paper=False）のクライアントの`get_board()`
  （読み取り専用・発注を伴わない）を使うこと
- 同一銘柄への注文は5件が上限（利用規定第3条18項）、発注APIは5件/秒の流量制限がある

## 信用新規発注時のexchange指定について

`send_margin_order()`に`exchange=1`（東証）を指定すると、`Code:100368「現在、株式信用新規の
注文は抑止されております」`で拒否される。API経由の信用新規発注では市場コード「1（東証）」の
直接指定ができない仕様のため、`exchange=9`（SOR）または`27`（東証+）を指定する必要がある。
`get_board()`（板情報の読み取り）は`exchange=1`のままで問題ない。影響を受けるのは
発注（`sendorder`）のみ。
"""
from __future__ import annotations

from dataclasses import dataclass

import requests

# 本番 / 検証用でポートが異なる
PORT_LIVE = 18080
PORT_PAPER = 18081


class KabuApiError(Exception):
    """kabuステーションAPIがエラーを返した場合。本文（エラーコード・メッセージ）を含む。"""


def _raise_for_status_with_body(res: requests.Response) -> None:
    """requestsの`raise_for_status()`と違い、エラー時にレスポンス本文（本当の原因）を例外メッセージに含める。"""
    if res.status_code >= 400:
        raise KabuApiError(f"{res.status_code} {res.reason} — レスポンス本文: {res.text}")


@dataclass
class KabuClient:
    api_password: str
    paper: bool = False   # True=検証用(ポート18081) / False=本番(ポート18080)
    _token: str | None = None

    @property
    def base_url(self) -> str:
        port = PORT_PAPER if self.paper else PORT_LIVE
        return f"http://localhost:{port}/kabusapi"

    def get_token(self) -> str:
        """POST /token でAPIトークンを取得する。24時間有効、失効したら再取得が必要。"""
        res = requests.post(
            f"{self.base_url}/token",
            json={"APIPassword": self.api_password},
            timeout=10,
        )
        _raise_for_status_with_body(res)
        self._token = res.json()["Token"]
        return self._token

    def _headers(self) -> dict:
        if not self._token:
            self.get_token()
        return {"X-API-KEY": self._token, "Content-Type": "application/json"}

    def get_board(self, symbol: str, exchange: int = 1) -> dict:
        """GET /board/{symbol}@{exchange} で現在値・始値・前日終値などを取得する。

        exchange: 1=東証。レスポンスの主なフィールド:
          CurrentPrice, PreviousClose, OpeningPrice, HighPrice, LowPrice, TradingVolume,
          Symbol, SymbolName, SecurityType, Exchange, ExchangeName, VWAP, Buy1〜10/Sell1〜10（各Price/Qty）

        ⚠️ 検証用環境（paper=True）はこのエンドポイントが全項目nullを返す（市場データ未ミラー）。
        価格データが必要な処理は本番（paper=False）のクライアントを使うこと。
        """
        res = requests.get(
            f"{self.base_url}/board/{symbol}@{exchange}",
            headers=self._headers(),
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()

    def get_orders(self, product: int = 2) -> list[dict]:
        """GET /orders で注文一覧（状態・約定状況）を取得する。product=2は信用。"""
        res = requests.get(
            f"{self.base_url}/orders",
            headers=self._headers(),
            params={"product": product},
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()

    def get_positions(self, product: int = 2) -> list[dict]:
        """GET /positions で保有建玉一覧を取得する。product=2は信用。"""
        res = requests.get(
            f"{self.base_url}/positions",
            headers=self._headers(),
            params={"product": product},
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()

    def send_margin_order(
        self,
        *,
        symbol: str,
        exchange: int,
        side: str,             # "1"=売 "2"=買
        qty: int,
        price: float,
        margin_trade_type: int,   # 1=制度信用 2=一般信用 3=一般信用(デイトレ)
        cash_margin: int,          # 2=信用新規 3=信用返済
        front_order_type: int,     # 10=成行 20=指値 等（要検証・APIドキュメント参照）
        expire_day: int = 0,       # 0=当日
        deliv_type: int = 0,       # 受渡方法。信用新規は0（現物売りのときのみ1/2等を使う）
    ) -> dict:
        """POST /sendorder で信用取引の注文を出す。

        ⚠️ 本番（mode=live）で実際に資金を使って発注する関数です。内容を十分理解し、
        小さい金額で動作確認してから有効化してください。
        """
        body = {
            "Symbol": symbol,
            "Exchange": exchange,
            "SecurityType": 1,
            "Side": side,
            "CashMargin": cash_margin,
            "MarginTradeType": margin_trade_type,
            "DelivType": deliv_type,
            "AccountType": 4,
            "Qty": qty,
            "FrontOrderType": front_order_type,
            "Price": price,
            "ExpireDay": expire_day,
        }
        res = requests.post(
            f"{self.base_url}/sendorder",
            headers=self._headers(),
            json=body,
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()

    def send_margin_stop_order(
        self,
        *,
        symbol: str,
        exchange: int,
        side: str,                  # "1"=売 "2"=買
        qty: int,
        trigger_price: float,       # この価格に達したら発動
        margin_trade_type: int,     # 1=制度信用 2=一般信用 3=一般信用(デイトレ)
        cash_margin: int,           # 3=信用返済（決済専用として使う想定）
        hold_id: str | None = None,  # 返済対象の建玉ID（/positionsの`ExecutionID`）。単一建玉のとき
        close_positions: list[dict] | None = None,  # 複数建玉にまたがるとき。[{"HoldID":..,"Qty":..}, ...]
        under_over: int = 1,        # 1=以下（下落で発動＝損切り） 2=以上（上昇で発動）
        expire_day: int = 0,
        deliv_type: int = 2,
    ) -> dict:
        """POST /sendorder で信用取引の逆指値（ストップ）注文を出す。FrontOrderType=30固定、
        発動後は成行で執行（AfterHitOrderType=1固定）。

        ⚠️ 本番（mode=live）で実際に資金を使って発注する関数です。内容を十分理解し、
        小さい金額で動作確認してから有効化してください。

        フィールドの根拠: kabuステーションAPI公式リポジトリのサンプルコード
        `sample/Python/kabusapi_sendorder_margin_pay_ClosePositions.py`
        （https://github.com/kabucom/kabusapi ）に基づき、`DelivType=2`・`ClosePositions`
        （`HoldID`＋`Qty`）の構成にしている。`ReverseLimitOrder`の`TriggerSec`/`UnderOver`/
        `AfterHitOrderType`の値もこの公式サンプルと一致する。
          TriggerSec=1: 対象銘柄自体の価格を条件にする（2=日経225, 3=TOPIXは未対応・未使用）
          UnderOver: 1=トリガー価格以下で発動（損切り） / 2=以上で発動
          AfterHitOrderType=1: 発動後は成行で執行（指値での執行は未対応）
          DelivType=2: 信用返済では新規（0）と異なり「お預り金を指定」の2を使う
          hold_id / ClosePositions: 信用返済では返済対象の建玉をHoldID（`get_positions()`の
          `ExecutionID`）で明示指定する（自動選択の`ClosePositionOrder`とは併用不可・排他）。
          未指定のまま送ると`Code:1009001「建玉が選択されていません。」`で拒否される。

        なお、**kabuステーションAPIは同一建玉に対して複数の返済注文を同時に出すことができない**
        （kabu.com公式リポジトリのコントリビューター回答、GitHub Issue #1362「同一の建玉に対し、
        複数の返済注文を出すことはできません。」）。これが、GUIの「時間指定W指値」に相当するOCO注文
        （利確と損切りをセットで出す注文）がAPIで公式サポートされない理由である。このメソッドで
        損切りの逆指値を出している間は、同じ建玉に対して他の決済注文（利確の指値など）を追加で
        出すことはできない（`Code:1009001`で拒否される）。利確も自動化する場合は、先に
        `cancel_order()`でこの逆指値をキャンセルしてから`send_margin_close_order()`を呼ぶ必要がある
        （`scripts/watch_take_profit.py`参照）。

        1回の成行注文が複数の建玉（`ExecutionID`が別々）に分かれて約定することがある
        （例: 200株の注文が100株×2の建玉になる）。`hold_id`は単一建玉のときだけ使い、
        複数建玉にまたがる場合は`close_positions`に
        `[{"HoldID": id1, "Qty": qty1}, {"HoldID": id2, "Qty": qty2}, ...]`を渡すこと
        （`ClosePositions`は元々配列で複数建玉を1回の注文にまとめられる仕様）。
        """
        if close_positions is None:
            if hold_id is None:
                raise ValueError("hold_id または close_positions のいずれかを指定してください")
            close_positions = [{"HoldID": hold_id, "Qty": qty}]
        body = {
            "Symbol": symbol,
            "Exchange": exchange,
            "SecurityType": 1,
            "Side": side,
            "CashMargin": cash_margin,
            "MarginTradeType": margin_trade_type,
            "DelivType": deliv_type,
            "AccountType": 4,
            "Qty": qty,
            "ClosePositions": close_positions,
            "FrontOrderType": 30,
            "Price": 0,  # 逆指値ではPriceは使わない（ReverseLimitOrder側で指定）
            "ExpireDay": expire_day,
            "ReverseLimitOrder": {
                "TriggerSec": 1,
                "TriggerPrice": trigger_price,
                "UnderOver": under_over,
                "AfterHitOrderType": 1,
                "AfterHitPrice": 0,
            },
        }
        res = requests.post(
            f"{self.base_url}/sendorder",
            headers=self._headers(),
            json=body,
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()

    def send_margin_close_order(
        self,
        *,
        symbol: str,
        exchange: int,
        side: str,                # "1"=売 "2"=買
        qty: int,
        hold_id: str | None = None,  # 返済対象の建玉ID（/positionsの`ExecutionID`）。単一建玉のとき
        close_positions: list[dict] | None = None,  # 複数建玉にまたがるとき。send_margin_stop_order()参照
        margin_trade_type: int,   # 1=制度信用 2=一般信用 3=一般信用(デイトレ)
        front_order_type: int,    # 10=成行 20=指値
        price: float = 0,         # 指値のときの価格。成行(10)なら0
        expire_day: int = 0,
    ) -> dict:
        """POST /sendorder で信用取引の通常の返済注文（指値の利確など）を出す。逆指値の予約注文
        ではなく、即時に有効になる指値・成行注文に使う。

        ⚠️ 本番（mode=live）で実際に資金を使って発注する関数です。内容を十分理解し、
        小さい金額で動作確認してから有効化してください。

        フィールドの根拠: `send_margin_stop_order()`と同じ公式サンプル
        （`sample/Python/kabusapi_sendorder_margin_pay_ClosePositions.py`）に基づく
        （`DelivType=2`固定・`ClosePositions`で`HoldID`指定）。

        ⚠️ **kabuステーションAPIは同一建玉に対して複数の返済注文を同時に出せない**
        （GitHub Issue #1362）。この建玉にすでに`send_margin_stop_order()`等で出した
        逆指値の予約注文が生きている場合、このメソッドの呼び出しは`Code:1009001`で
        拒否される。先に`cancel_order()`でキャンセルしてから呼ぶこと
        （`scripts/watch_take_profit.py`参照）。

        複数建玉にまたがる場合は`hold_id`の代わりに`close_positions`を渡すこと
        （`send_margin_stop_order()`のdocstring参照）。
        """
        if close_positions is None:
            if hold_id is None:
                raise ValueError("hold_id または close_positions のいずれかを指定してください")
            close_positions = [{"HoldID": hold_id, "Qty": qty}]
        body = {
            "Symbol": symbol,
            "Exchange": exchange,
            "SecurityType": 1,
            "Side": side,
            "CashMargin": 3,
            "MarginTradeType": margin_trade_type,
            "DelivType": 2,
            "AccountType": 4,
            "Qty": qty,
            "ClosePositions": close_positions,
            "FrontOrderType": front_order_type,
            "Price": price,
            "ExpireDay": expire_day,
        }
        res = requests.post(
            f"{self.base_url}/sendorder",
            headers=self._headers(),
            json=body,
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()

    def cancel_order(self, *, order_id: str) -> dict:
        """PUT /cancelorder で指定した注文をキャンセルする。

        ⚠️ 本番（mode=live）で実際の注文をキャンセルする関数です。内容を十分理解してから
        使用してください。

        フィールドの根拠: kabuステーションAPI公式リポジトリのサンプル
        （`sample/Python/kabusapi_cancelorder.py`）に基づく。POSTではなくPUTを使う点に注意。
        """
        body = {"OrderID": order_id}
        res = requests.put(
            f"{self.base_url}/cancelorder",
            headers=self._headers(),
            json=body,
            timeout=10,
        )
        _raise_for_status_with_body(res)
        return res.json()
