"""daytradeアプリ エントリーポイント。ページ構成（ホーム／取引履歴／設定）を定義するだけの薄い層。

実際の画面は views/ 配下の各ファイルに実装する。
"""
import streamlit as st

from common.auth import require_password

st.set_page_config(page_title="デイトレbot", page_icon="📈", layout="wide")

require_password("ADMIN_PASSWORD_HASH", label="パスワード")

pages = [
    st.Page("views/home.py", title="ホーム", icon="🏠", default=True),
    st.Page("views/history.py", title="取引履歴", icon="📋"),
    st.Page("views/chart.py", title="チャート", icon="📊"),
    st.Page("views/settings.py", title="設定", icon="⚙️"),
]
st.navigation(pages, position="top").run()
