"""売買判断の純粋ロジック（Basel trade/strategy.md・guardrails.md の定義をコード化したもの）。

kabuステーションAPIやSupabaseに依存しない、テストしやすい関数だけを集める。
実際の発注・API呼び出しは scripts/run_daily.py・common/kabu_client.py の役目。

数値の意味は Basel リポジトリの trade/guardrails.md を正本とする。
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def compute_shares(budget_jpy: float, price: float) -> int:
    """予算額と価格から株数を逆算する。100株単位(単元株)に切り捨て。

    価格が0以下、または予算額で100株も買えない場合は0を返す。
    """
    if price is None or price <= 0 or budget_jpy is None or budget_jpy <= 0:
        return 0
    return math.floor(budget_jpy / price / 100) * 100


def gap_pct(prev_close: float, open_price: float) -> float:
    """前日終値に対する当日始値の騰落率(%)。"""
    if not prev_close:
        raise ValueError("prev_close must be positive")
    return (open_price / prev_close - 1) * 100


def is_gap_within_limit(prev_close: float, open_price: float, max_gap_up_pct: float) -> bool:
    """ギャップアップが許容上限以内かどうか（下落方向は制限しない＝v1は買いのみのため）。

    浮動小数点の丸め誤差でちょうど境界値が僅かに超過判定されないよう、微小な許容誤差を持たせる。
    """
    return gap_pct(prev_close, open_price) <= max_gap_up_pct + 1e-9


def compute_exit_prices(entry_price: float, take_profit_pct: float, stop_loss_pct: float) -> tuple[int, int]:
    """利確・損切りの指値/逆指値価格を計算する（円未満四捨五入）。

    【注意】呼値（最小価格変動単位）は価格帯によって1円より大きい場合があり、
    ここでの単純な四捨五入では呼値に乗らず発注が弾かれる可能性がある
    （trade/strategy.md 参照）。実発注前に呼値表への対応を検討すること。
    """
    take_profit_price = round(entry_price * (1 + take_profit_pct / 100))
    stop_loss_price = round(entry_price * (1 - stop_loss_pct / 100))
    return take_profit_price, stop_loss_price


@dataclass
class EntryDecision:
    action: str          # "buy" / "skip"
    reason: str           # 人間が読める理由
    shares: int = 0
    entry_price: float | None = None
    take_profit_price: int | None = None
    stop_loss_price: int | None = None


def decide_entry(
    *,
    prev_close: float,
    open_price: float | None,
    budget_jpy: float,
    max_gap_up_pct: float,
    take_profit_pct: float,
    stop_loss_pct: float,
    start_price_confirmed: bool,
) -> EntryDecision:
    """1銘柄ぶんのエントリー判断。始値確定前に呼ぶ場合は start_price_confirmed=False、open_price=Noneでよい。"""
    if not start_price_confirmed or open_price is None:
        return EntryDecision(action="skip", reason="始値が確定しなかった（待機時間切れ）")

    gap = gap_pct(prev_close, open_price)
    if gap > max_gap_up_pct:
        return EntryDecision(action="skip", reason=f"ギャップ{gap:+.2f}%が上限+{max_gap_up_pct}%を超過")

    shares = compute_shares(budget_jpy, open_price)
    if shares <= 0:
        return EntryDecision(action="skip", reason=f"予算額{budget_jpy:,.0f}円で100株も買えない（始値{open_price}円）")

    take_profit_price, stop_loss_price = compute_exit_prices(open_price, take_profit_pct, stop_loss_pct)
    return EntryDecision(
        action="buy",
        reason=f"ギャップ{gap:+.2f}%は許容内。成行で新規買い",
        shares=shares,
        entry_price=open_price,
        take_profit_price=take_profit_price,
        stop_loss_price=stop_loss_price,
    )


if __name__ == "__main__":
    # 簡易セルフテスト（pytest未導入のため素朴なassertで代用）
    assert compute_shares(100_000, 1000) == 100        # 100株ちょうど買える
    assert compute_shares(100_000, 500) == 200          # 200株買える
    assert compute_shares(100_000, 1030) == 0            # 100株(103,000円)は予算オーバー→0株
    assert compute_shares(0, 1000) == 0

    assert abs(gap_pct(1000, 1050) - 5.0) < 1e-9
    assert is_gap_within_limit(1000, 1050, 5.0) is True
    assert is_gap_within_limit(1000, 1051, 5.0) is False

    tp, sl = compute_exit_prices(1000, 5.0, 5.0)
    assert tp == 1050 and sl == 950

    # 予算10万円で買えるのは、株価がおおむね1000円以下の銘柄に限られる点に注意
    # （100株×1000円=10万円がちょうど境界。1000円を超えると100株も買えず0株になる）
    d = decide_entry(
        prev_close=950, open_price=990, budget_jpy=100_000,
        max_gap_up_pct=5.0, take_profit_pct=5.0, stop_loss_pct=5.0,
        start_price_confirmed=True,
    )
    assert d.action == "buy" and d.shares == 100
    assert d.take_profit_price > d.entry_price > d.stop_loss_price

    d2 = decide_entry(
        prev_close=1000, open_price=1060, budget_jpy=100_000,
        max_gap_up_pct=5.0, take_profit_pct=5.0, stop_loss_pct=5.0,
        start_price_confirmed=True,
    )
    assert d2.action == "skip" and "ギャップ" in d2.reason

    d3 = decide_entry(
        prev_close=1000, open_price=None, budget_jpy=100_000,
        max_gap_up_pct=5.0, take_profit_pct=5.0, stop_loss_pct=5.0,
        start_price_confirmed=False,
    )
    assert d3.action == "skip" and "始値" in d3.reason

    d4 = decide_entry(
        prev_close=1000, open_price=1040, budget_jpy=100_000,
        max_gap_up_pct=5.0, take_profit_pct=5.0, stop_loss_pct=5.0,
        start_price_confirmed=True,
    )
    assert d4.action == "skip" and "100株" in d4.reason  # ギャップ+4%は許容内だが予算不足で0株

    print("すべてのセルフテストが通りました。")
