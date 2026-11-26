-- daytrade-bot 用 Supabase テーブル定義
-- Supabase の SQL Editor に貼り付けて実行してください（stock-appと同じSupabaseプロジェクトでOK）
-- 2026-09-12: エントリー方式を指値→成行に変更（migrations/2026-09-12_entry_method_market_order.sql）。
-- 既存環境はこのファイルではなくmigrations/以下を実行すること（このファイルは新規構築用）。

-- 設定画面(pages/1_設定.py)で編集する購入条件・リスク上限(1行のみ運用)
create table if not exists daytrade_settings (
    id int primary key default 1,
    mode text not null default 'log_only',        -- log_only / paper / live
    max_positions int,                              -- 購入件数の上限
    market_filter text not null default 'すべて',    -- すべて/スタンダード/プライム/グロース
    budget_per_position_jpy int,                     -- 1銘柄あたりの予算額(円)
    start_price_wait_minutes int,                    -- 始値確定を待つ最大時間(分)。過ぎたら見送り
    max_gap_up_pct numeric(5,2),                     -- ギャップアップの許容上限(前日終値比・%)。超えたら成行で買わず見送り
    take_profit_pct numeric(5,2),                    -- 利確ライン(約定価格+%)
    stop_loss_pct numeric(5,2),                       -- 損切りライン(約定価格-%)
    -- 以下8列は2026-09-27時点で未使用（設定画面から撤去済み。列はDB互換性のため残置、
    -- 削除の必要が生じたら別途migration）。
    -- session/force_close_minutes_before_close: 前引け強制決済はタスクスケジューラの
    -- 固定起動時刻(force_close_all.py、毎営業日11:10頃)で管理しており、この値は一度も
    -- 読まれていなかった。
    -- daily_max_loss_jpy/weekly_max_loss_jpy/max_orders_per_day: 「キルスイッチ」として
    -- 設定画面に存在したが、実際に当日の損益や発注回数を集計して判定する処理がどこにも
    -- 実装されておらず、値を保存するだけの死んだ設定だった。
    -- exclude_earnings_day/exclude_margin_ineligible/exclude_not_daytrade_margin_eligible:
    -- 発注失敗時のフォールバック（複数候補を順に試す既存の仕組み）で実害はほぼ吸収できると
    -- 判断し、実装を見送った経緯がある。
    session text not null default '前場',
    force_close_minutes_before_close int,
    daily_max_loss_jpy int,
    weekly_max_loss_jpy int,
    max_orders_per_day int,
    exclude_earnings_day boolean not null default true,
    exclude_margin_ineligible boolean not null default true,
    exclude_not_daytrade_margin_eligible boolean not null default true,
    updated_at timestamptz not null default now(),
    constraint daytrade_settings_single_row check (id = 1)
);

insert into daytrade_settings (id) values (1) on conflict (id) do nothing;

-- 売買履歴・シミュレーションログ（Stage A=run_daily.pyのlog_onlyシミュレーションも含む）
create table if not exists daytrade_trades (
    id bigserial primary key,
    trade_date date not null,
    ticker text,                       -- 「おすすめ無しの日」はnull
    name text,
    side text not null,               -- buy / sell
    price numeric(10,2),
    shares int,
    order_type text,                  -- 新規 / 利確 / 損切り / 強制決済
    pnl_jpy numeric(12,2),             -- 決済時の損益(未決済はnull)
    status text not null default 'open',  -- would_buy / skipped_* / open / closed 等
    mode text not null default 'log_only',  -- log_only(Stage A) / paper(Stage B) / live(Stage C)
    note text,                         -- 判断理由の自由記述
    created_at timestamptz not null default now()
);

-- 個人用アプリのため、認証はアプリ層のパスワードで行い、RLSは無効化する
alter table daytrade_settings disable row level security;
alter table daytrade_trades disable row level security;
