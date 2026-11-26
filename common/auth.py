"""シンプルなパスワード認証(単一ユーザー想定。stock-appと同じ実装)。

平文パスワードは保存せず、SHA-256ハッシュをsecrets/envに置いて比較する。
実際のパスワードは scripts/hash_password.py でハッシュ化してから設定する。
"""
from __future__ import annotations

import hashlib

import streamlit as st

from .config import get_config


def _hash(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def require_password(secret_key: str, label: str = "パスワード") -> None:
    """認証済みでなければログインフォームを表示し、以降の描画を止める。"""
    session_key = f"authenticated_{secret_key}"
    if st.session_state.get(session_key):
        return

    st.title("ログイン")
    password = st.text_input(label, type="password")
    if st.button("ログイン"):
        expected_hash = get_config(secret_key)
        if expected_hash and _hash(password) == expected_hash:
            st.session_state[session_key] = True
            st.rerun()
        else:
            st.error("パスワードが違います")
    st.stop()
