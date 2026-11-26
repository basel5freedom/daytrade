"""環境変数 / Streamlit secrets のどちらからでも設定値を読めるようにする薄いラッパー。

ローカル・GitHub Actionsでは .env(python-dotenv)経由の環境変数、
Streamlit Community Cloudでは st.secrets を使うため、呼び出し側が
どちらの実行環境かを意識しなくて済むようにしている。(stock-appと同じ実装)
"""
from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()


def get_config(key: str) -> str | None:
    try:
        import streamlit as st

        if key in st.secrets:
            return st.secrets[key]
    except Exception:
        pass
    return os.environ.get(key)
