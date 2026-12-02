"""設定画面(購入条件・リスク上限)。"""
import streamlit as st

from common import db, validate
from common.style import inject

inject()

# scripts/run_live_once.py の SESSION_END_TIME と揃えること（値を変えたら両方直す）。
SESSION_END_TIME = {"前場": "11:10", "後場": "15:10"}

st.title("⚙️ 設定")
st.caption(
    "**検証用／本番に切り替えて実際に発注させる前に、必須項目をすべて確定させてください。**"
)

settings = db.get_settings()

# ---------------------------------------------------------------- 現在の設定の概要
_mode_label = {"log_only": "🟡 ログのみ", "paper": "🔵 検証用API", "live": "🔴 本番発注"}
with st.container(border=True):
    st.subheader("現在の設定の概要")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("運用モード", _mode_label.get(settings.get("mode"), "—"))
    c2.metric("購入件数", settings.get("max_positions") or "未設定")
    c3.metric("予算額", f"{settings['budget_per_position_jpy']:,}円" if settings.get("budget_per_position_jpy") else "未設定")
    c4.metric("市場フィルタ", settings.get("market_filter") or "未設定")
    c5, c6, c7 = st.columns(3)
    c5.metric("利確", f"+{settings['take_profit_pct']}%" if settings.get("take_profit_pct") is not None else "未設定")
    c6.metric("損切り", f"-{settings['stop_loss_pct']}%" if settings.get("stop_loss_pct") is not None else "未設定")
    c7.metric("決済セッション", settings.get("session") or "前場")

st.divider()

st.subheader("運用モード")
st.caption("システムが実際に注文を出すかどうかを切り替えます。最初は「ログのみ」で動作を確認し、段階的に進めます。")
mode_options = ["log_only", "paper", "live"]
mode_labels = {"log_only": "ログのみ（発注しない）", "paper": "検証用API（試験発注）", "live": "本番発注"}
mode_help = {
    "log_only": "実際には注文を出さず、「条件通りなら買う/売るはずだった」という記録だけ残します。一番安全に動作確認できます。",
    "paper": "kabuステーションの検証用の仕組みを使い、本物のお金を使わずに注文の流れだけ試します。",
    "live": "実際にお金を使って売買します。全項目が確定していないと選べません。",
}
mode = st.radio(
    "モード",
    options=mode_options,
    format_func=lambda m: mode_labels[m],
    index=mode_options.index(settings.get("mode", "log_only")),
    help="検証用／本番への切替は必須項目がすべて確定してから。",
)
st.caption(f"ℹ️ {mode_help[mode]}")

st.subheader("購入条件")
col1, col2 = st.columns(2)
with col1:
    max_positions = st.number_input(
        "購入件数の上限", min_value=0, max_value=5,
        value=int(settings["max_positions"]) if settings.get("max_positions") is not None else 0,
        help="1日に何銘柄まで買うかの上限です。AIおすすめ株アプリが順位をつけた銘柄の上位から順に、"
             "この件数ぶん買えるまで候補を評価します（1位が見送り／発注失敗なら2位、それもダメなら"
             "3位…と、上位5位まで順に試します）。"
             "例: 上限2件で1位・2位が見送りなら3位・4位を購入。上限に達したらそこで打ち切ります。"
             "おすすめが少ない日は、それより少ない件数（0件＝買わない日）になります。"
             "0のままだと発注しません（未設定扱い）。"
             "**AIおすすめ株アプリ側の「おすすめ数」を超えても意味が無いので注意**"
             "（例: 向こうが1件しか出していなければ、ここを3にしても買えるのは1件）。"
             "**上限は5件です。** 1銘柄あたりの予算額は独立にかかるため、"
             "5件買えると資金拘束額は最大5倍になります。1日の発注回数（新規・損切り・決済）も"
             "1銘柄につき最大3件使うため、5件なら最大15件程度になる点に注意してください。",
    )
with col2:
    market_filter = st.selectbox(
        "市場フィルタ",
        options=["すべて", "スタンダード", "プライム", "グロース"],
        index=["すべて", "スタンダード", "プライム", "グロース"].index(settings.get("market_filter") or "すべて"),
        help="東京証券取引所の市場区分で対象を絞れます（プライム＝大企業中心、スタンダード＝中堅、"
             "グロース＝新興企業）。「すべて」なら区分を気にせず順位だけで選びます。"
             "**AIおすすめ株アプリ側で選ばれていない市場を指定すると、候補が常に0件になります**"
             "（迷ったら「すべて」のままにしてください）。",
    )

budget_per_position_jpy = st.number_input(
    "1銘柄あたりの予算額（円）", min_value=0, step=10000,
    value=int(settings["budget_per_position_jpy"]) if settings.get("budget_per_position_jpy") is not None else 0,
    help="1つの銘柄に使うお金の目安です。実際に買う株数はこの金額と当日の株価から自動計算されます"
         "（floor(予算額÷約定価格÷100)×100株＝100株単位に切り捨て）。100株も買えない銘柄はその日は見送ります。"
         "信用取引のため、実際に動かせる金額（建玉サイズ）はこの予算額より大きくなります（レバレッジ）。",
)

st.subheader("エントリー（成行）")
st.caption(
    "株が売買を始める「始値」は、実際に取引が始まるまで分かりません。そのため、値段を指定する「指値」ではなく、"
    "「いくらでもいいから買う」という「成行」注文を使います。9:00に始値が確定するのを待ってから、"
    "急騰しすぎていないか確認したうえで成行で買う、という流れです。"
)
col_a, col_b = st.columns(2)
with col_a:
    start_price_wait_minutes = st.number_input(
        "始値確定の待機時間（分）", min_value=0, max_value=60, step=1,
        value=int(settings["start_price_wait_minutes"]) if settings.get("start_price_wait_minutes") is not None else 0,
        help="株式市場は9:00に始まりますが、注文が偏った銘柄はスタートが少し遅れることがあります"
             "（「特別気配」と呼ばれる状態）。この時間だけ待ち、それでも始値が確定しなければ、"
             "その銘柄は今日はあきらめて見送ります。",
    )
with col_b:
    max_gap_up_pct = st.number_input(
        "ギャップアップの許容上限（前日終値比・%）", min_value=0.0, step=0.1,
        value=float(settings["max_gap_up_pct"]) if settings.get("max_gap_up_pct") is not None else 0.0,
        help="前日の終値と比べて、始値が何%以上高く始まったら「今日は見送る」かの基準です。"
             "急騰しすぎた株を高値づかみしてしまうリスク（寄り天リスク）を避けるためのものです。",
    )

st.subheader("利確・損切り・決済")
col3, col4 = st.columns(2)
with col3:
    take_profit_pct = st.number_input(
        "利確ライン（約定価格+%）", min_value=0.0, step=0.1,
        value=float(settings["take_profit_pct"]) if settings.get("take_profit_pct") is not None else 0.0,
        help="買った値段より何%上がったら、自動的に売って利益を確定するか、です。",
    )
with col4:
    stop_loss_pct = st.number_input(
        "損切りライン（約定価格-%）", min_value=0.0, step=0.1,
        value=float(settings["stop_loss_pct"]) if settings.get("stop_loss_pct") is not None else 0.0,
        help="買った値段より何%下がったら、自動的に売って損失を止めるか、です。",
    )

session = st.radio(
    "決済セッション", options=["前場", "後場"],
    index=["前場", "後場"].index(settings.get("session") or "前場"),
    horizontal=True,
    help="利確・損切りいずれにも届かなかった建玉を、前場（11:10頃）と後場（15:10頃）の"
         "どちらで強制決済するかです。ここで選んだセッションに応じて、"
         "`run_live_once.py`が起動する利確監視の終了時刻（前場=11:10／後場=15:10）が自動的に"
         "切り替わります。**ただし、実際に強制決済を実行する`force_close_all.py`の起動時刻は"
         "Windowsタスクスケジューラ側の設定なので、ここで選んだセッションに合わせて、"
         "下記「⏰ Windowsタスクスケジューラの設定方法」の③のタスクの時刻もあわせて"
         "手動で変更してください**（アプリ側からタスクスケジューラの時刻は変更できません）。",
)

st.divider()

# フォームの現在の入力値（保存前でも「保存」ボタン・下のシミュレーションの両方から使う）
current_values = {
    "mode": mode,
    "max_positions": max_positions or None,
    "market_filter": market_filter,
    "budget_per_position_jpy": budget_per_position_jpy or None,
    "start_price_wait_minutes": start_price_wait_minutes or None,
    "max_gap_up_pct": max_gap_up_pct if max_gap_up_pct > 0 else None,
    "take_profit_pct": take_profit_pct if take_profit_pct > 0 else None,
    "stop_loss_pct": stop_loss_pct if stop_loss_pct > 0 else None,
    "session": session,
}

if st.button("保存", type="primary"):
    missing = validate.missing_fields(current_values)
    if mode in ("paper", "live") and missing:
        st.error(
            f"モード「{mode_labels[mode]}」にするには、次の項目を確定させてください:\n\n"
            + "\n".join(f"- {m}" for m in missing)
        )
    else:
        db.update_settings(current_values)
        st.success("設定を保存しました。")
        st.rerun()

st.divider()
st.subheader("⏰ Windowsタスクスケジューラの設定方法")
st.caption(
    "このbotは常駐プログラムではなく、Windowsのタスクスケジューラが決まった時刻に4本のスクリプトを"
    "起動することで動いています。**「前場で運用するか、後場で運用するか」はアプリの設定ではなく、"
    "ここで登録するタスクの起動時刻そのものに反映されます。**"
)
task_scheduler_doc = """
| タスク | プログラム / 引数 | 開始場所 | トリガー（例） | 権限・条件 |
|---|---|---|---|---|
| ①朝のログイン | `python` / `scripts\\auto_login_kabu.py` | このアプリのフォルダ | 毎日・平日・8:00頃 | **「最上位の特権で実行する」に必須でチェック**（`tscon`が管理者権限を要求するため）／「ユーザーがログオンしているときのみ実行する」 |
| ②買い注文 | `python` / `scripts\\run_live_once.py` | このアプリのフォルダ | 毎日・平日・**9:00**頃 | 「ユーザーがログオンしているかどうかにかかわらず実行する」 |
| ③前引け/後引け強制決済 | `python` / `scripts\\force_close_all.py` | このアプリのフォルダ | 毎日・平日・**前場なら11:10頃、後場なら15:10頃** | 「ユーザーがログオンしているかどうかにかかわらず実行する」 |
| ④夕方の終了 | `python` / `scripts\\close_kabu.py` | このアプリのフォルダ | 毎日・平日・15:30頃以降 | 「ユーザーがログオンしているときのみ実行する」 |
"""
st.markdown(task_scheduler_doc)
st.caption(
    "②③は画面操作を一切行わないため「ユーザーがログオンしているかどうかにかかわらず実行する」を"
    "推奨します（PCを直接操作中に誤ってタスクのコンソールウィンドウへキー入力が届き、"
    "タスクが強制終了してしまう事故を避けるため）。①は`tscon`によるセッション操作が必要なため、"
    "必ず「ユーザーがログオンしているときのみ実行する」のままにしてください。"
)
st.warning(
    "**「後場」に切り替える場合の注意**: 上の「決済セッション」を「後場」にすると、"
    "②`run_live_once.py`が自動起動する利確監視（`watch_take_profit.py`）の終了時刻が自動的に"
    "`15:10`に切り替わります。**ただし③のタスクの実際の起動時刻はWindows"
    "タスクスケジューラ側の設定なので、アプリからは変更できません。** 決済セッションを「後場」に"
    "変更したら、③のタスクの起動時刻も忘れずに15:10頃に手動で変更してください（ここがずれると、"
    "利確監視は15:10まで動くのに強制決済は11:10に来てしまう、といったズレが起きます）。"
)

st.divider()
st.subheader("📋 この設定だとどう動くか（時系列シミュレーション）")
st.caption("上のフォームの現在の入力内容をもとに、保存前でもここで確認できます。")


def _n(value, unit="", none_text="【未設定】"):
    if value in (None, 0, 0.0):
        return none_text
    if isinstance(value, float):
        return f"{value:g}{unit}"
    return f"{value:,}{unit}"


mode_intro = {
    "log_only": "※現在は「ログのみ」モードのため、以下は**実際には注文を出さず記録だけ**します。",
    "paper": "※現在は「検証用API」モードのため、以下は**本物のお金を使わない試験発注**として行われます。",
    "live": "※現在は「本番発注」モードのため、以下は**実際のお金で売買**されます。",
}
st.info(mode_intro[mode])

timeline = f"""
1. **7:00** AIおすすめ株アプリが本日のおすすめ株を選定します（市場フィルタ「{market_filter}」の中から順位付け）。
2. **9:00** システムが、おすすめ順位の**上位5位まで**を候補プールとして、順位が高い方から順番に、
   始値が確定するのを最大 **{_n(start_price_wait_minutes, '分')}** 待ちます。
3. **始値が確定したら**、候補ごとに前日終値と比べたギャップ（値上がり幅）を個別に確認します。
   - **+{_n(max_gap_up_pct, '%')} 以内** → 成行（成り行き）で新規に買います
     （株数は予算額 **{_n(budget_per_position_jpy, '円')}** ÷ 始値から自動計算、100株単位）
   - **+{_n(max_gap_up_pct, '%')} を超えていた場合、または発注がAPIエラーで拒否された場合**
     → その候補は見送り、**購入件数の上限（{_n(max_positions, '件')}）に達していなければ**
     次の順位の候補の判定に進みます
   - **{_n(start_price_wait_minutes, '分')} 待っても始値が確定しない場合** → その候補は見送ります
   - **購入できた件数が上限（{_n(max_positions, '件')}）に達したら、それ以降の候補は評価せず打ち切ります**
     （例: 上限2件で1位・2位が見送りなら3位・4位を購入し、5位は見ません）
4. **買えたら**（複数買えた場合はそれぞれについて）、買った値段（約定価格）を基準に
   **-{_n(stop_loss_pct, '%')} で損切り**の逆指値注文だけを、その場であらかじめ出しておきます
   （kabuステーションAPIは同一の建玉に複数の返済注文を出せないため、利確の注文はまだ出しません）。
   別プロセス（利確監視）が株価を定期的に監視し、**+{_n(take_profit_pct, '%')} の利確ラインに
   到達した瞬間だけ**「①さきほどの損切り逆指値をキャンセル → ②利確の指値注文を送信」という
   2段階の処理を自動で行います。利確ラインに届かなければ、損切りの逆指値はそのまま有効な状態で
   残り続けます。
5. **{session}の終了間際**になっても、利益確定・損切りのどちらにも達していない建玉があれば、
   **成行で強制的に売って手仕舞います**（翌日への持ち越しはしません）。利確監視の終了時刻は
   決済セッションの設定から自動計算されます（{session}なので**{SESSION_END_TIME.get(session, "11:10")}**）。
   ただし、実際に強制決済を実行するタスクの起動時刻はWindowsタスクスケジューラ側の設定なので、
   上記「⏰ Windowsタスクスケジューラの設定方法」の③のタスクも、このセッションに合わせて
   手動で時刻を揃えてください。
"""
st.markdown(timeline)

if validate.missing_fields(current_values):
    st.caption("⚠️ 上に「【未設定】」がある項目は、まだ値が決まっていません。")
