-- daytrade 用 Supabase テーブル定義
-- Supabase の SQL Editor に貼り付けて実行してください（stock-appと同じSupabaseプロジェクトでOK）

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
    -- 以下8列は設定画面には存在せず、アプリのコードからも読まれていない未使用列
    -- （列はDB互換性のため残置）。
    -- session/force_close_minutes_before_close: 前引け強制決済はタスクスケジューラの
    -- 固定起動時刻（force_close_all.py、毎営業日11:10頃）で管理しており、この値は
    -- 使われていない。
    -- daily_max_loss_jpy/weekly_max_loss_jpy/max_orders_per_day: 「キルスイッチ」
    -- （1日/週の損失上限での自動停止）に相当する列だが、当日の損益や発注回数を集計して
    -- 判定する処理は実装されていない。損失は「購入件数を絞る」「損切り%を設定する」ことで
    -- 自然に頭打ちになる設計に依存している
    -- exclude_earnings_day/exclude_margin_ineligible/exclude_not_daytrade_margin_eligible:
    -- 決算発表日・信用取引対象外銘柄の自動除外に相当する列だが、実装されていない。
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

-- 売買履歴・シミュレーションログ（run_daily.pyのlog_onlyシミュレーションも含む）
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
    mode text not null default 'log_only',  -- log_only / paper / live
    note text,                         -- 判断理由の自由記述
    created_at timestamptz not null default now()
);

-- 個人用アプリのため、認証はアプリ層のパスワードで行い、RLSは無効化する
alter table daytrade_settings disable row level security;
alter table daytrade_trades disable row level security;
