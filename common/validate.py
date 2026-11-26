"""設定(daytrade_settings)の必須項目チェック。

mode を paper(検証用APIでの試験発注) / live(本番発注) にするには、ここに挙げる項目が
すべて確定(NULLでない)している必要がある。log_only(発注しない)なら未確定でもよい。
Web画面(pages/1_設定.py)での保存時チェックと、将来のbot実行スクリプトの起動時チェックの
両方から使う共通ロジック。
"""
from __future__ import annotations

# (カラム名, 表示名)
REQUIRED_FOR_TRADING = [
    ("max_positions", "購入件数の上限"),
    ("budget_per_position_jpy", "1銘柄あたりの予算額"),
    ("start_price_wait_minutes", "始値確定の待機時間"),
    ("max_gap_up_pct", "ギャップアップの許容上限"),
    ("take_profit_pct", "利確ライン"),
    ("stop_loss_pct", "損切りライン"),
]


def missing_fields(settings: dict) -> list[str]:
    """未確定(None)の必須項目の表示名リストを返す（空リスト=全部確定済み）。"""
    return [label for key, label in REQUIRED_FOR_TRADING if settings.get(key) is None]
