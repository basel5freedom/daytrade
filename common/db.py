"""Supabase(Postgres)への読み書きをまとめたモジュール。"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache

from supabase import Client, create_client

from .config import get_config


@lru_cache
def get_client() -> Client:
    url = get_config("SUPABASE_URL")
    key = get_config("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError("SUPABASE_URL / SUPABASE_KEY が設定されていません")
    return create_client(url, key)


def get_settings() -> dict:
    res = get_client().table("daytrade_settings").select("*").eq("id", 1).single().execute()
    return res.data


def update_settings(values: dict) -> None:
    """設定を更新する。updated_at は呼び出し元の values に関わらず常に現在時刻で上書きする
    （テーブルに自動更新トリガーが無いため、ここで明示的に設定しないと「最終更新日時」が
    初回作成時のまま変わらないバグになる。2026-09-15 に発覚・修正）。"""
    payload = {**values, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()}
    get_client().table("daytrade_settings").update(payload).eq("id", 1).execute()


def get_trade_history(limit: int = 100) -> list[dict]:
    res = (
        get_client()
        .table("daytrade_trades")
        .select("*")
        .order("trade_date", desc=True)
        .limit(limit)
        .execute()
    )
    return res.data


def insert_trade_log(row: dict) -> dict | None:
    """daytrade_trades に1件記録する（log_only含む全モード共通のログ）。挿入した行を返す
    （2026-09-28〜。約定確定後にprice等を追記更新する`update_trade_log()`と組み合わせて使う）。"""
    res = get_client().table("daytrade_trades").insert(row).execute()
    return res.data[0] if res.data else None


def update_trade_log(row_id: int, values: dict) -> None:
    """daytrade_trades の既存の1行を更新する（2026-09-28〜）。

    買い注文の直後は約定価格が未確定のため一旦見込み値で記録し、建玉確認後に
    実際の約定単価が分かった時点でこれを使って上書きする、といった用途を想定。
    """
    get_client().table("daytrade_trades").update(values).eq("id", row_id).execute()


def get_trades_between(start_date, end_date) -> list[dict]:
    """daytrade_trades を期間指定で取得する（ダッシュボードの集計用）。"""
    res = (
        get_client()
        .table("daytrade_trades")
        .select("*")
        .gte("trade_date", str(start_date))
        .lte("trade_date", str(end_date))
        .order("trade_date")
        .execute()
    )
    return res.data


_MARKET_FILTER_TO_STOCK_APP = {
    "すべて": None,
    "スタンダード": "スタンダード",
    "プライム": "プライム",
    "グロース": "グロース",
}


def get_today_recommendations(rec_date, market_filter: str = "すべて", limit: int = 10) -> list[dict]:
    """stock-app(同じSupabaseプロジェクト)の recommendations テーブルを読む。

    stock-appのテーブルへの書き込みはしない(読み取り専用)。市場区分は
    stock-app側のmarket列(プライム/スタンダード/グロース)でフィルタする。
    """
    query = (
        get_client()
        .table("recommendations")
        .select("*")
        .eq("rec_date", str(rec_date))
        .order("rank")
    )
    market = _MARKET_FILTER_TO_STOCK_APP.get(market_filter)
    if market:
        query = query.eq("market", market)
    res = query.limit(limit).execute()
    return res.data
