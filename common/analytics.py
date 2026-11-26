"""daytrade_trades からダッシュボード用の集計を作る。

pnl_jpy が入っている行（＝決済済みの実トレード）だけを実績として集計する。
Stage A(log_only)のシミュレーションログ（pnl_jpyがnull）は実績には含めない。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Summary:
    trades: list[dict] = field(default_factory=list)
    total_pnl_jpy: float = 0.0
    trade_count: int = 0
    win_count: int = 0
    loss_count: int = 0

    @property
    def has_data(self) -> bool:
        return self.trade_count > 0

    @property
    def win_rate_pct(self) -> float | None:
        return (self.win_count / self.trade_count * 100) if self.trade_count else None

    @property
    def total_pnl_pct(self) -> float | None:
        """当日の損益率(%) ＝ 損益合計 ÷ 投資額合計。投資額(price×shares)が無い行は計算対象から除く。"""
        invested = sum(
            (t.get("price") or 0) * (t.get("shares") or 0)
            for t in self.trades
            if t.get("price") and t.get("shares")
        )
        if not invested:
            return None
        return self.total_pnl_jpy / invested * 100


def summarize(trades: list[dict]) -> Summary:
    """決済済み(pnl_jpyが入っている)行だけを対象に集計する。"""
    closed = [t for t in trades if t.get("pnl_jpy") is not None]
    wins = sum(1 for t in closed if t["pnl_jpy"] > 0)
    losses = sum(1 for t in closed if t["pnl_jpy"] < 0)
    return Summary(
        trades=closed,
        total_pnl_jpy=sum(t["pnl_jpy"] for t in closed),
        trade_count=len(closed),
        win_count=wins,
        loss_count=losses,
    )


def month_bounds(d: date) -> tuple[date, date]:
    start = d.replace(day=1)
    if d.month == 12:
        end = d.replace(day=31)
    else:
        next_month = d.replace(month=d.month + 1, day=1)
        end = next_month.replace(day=1)
        from datetime import timedelta
        end = end - timedelta(days=1)
    return start, end


def year_bounds(d: date) -> tuple[date, date]:
    return date(d.year, 1, 1), date(d.year, 12, 31)
