"""パスワードをSHA-256でハッシュ化するだけのユーティリティ(stock-appと同じ実装)。

平文パスワードをファイルやチャットに残さず、ここで生成したハッシュ値だけを
.env / secrets.toml の ADMIN_PASSWORD_HASH に設定する。

使い方:
    python scripts/hash_password.py
    (プロンプトが出るのでパスワードを入力する)
"""
import getpass
import hashlib


def main():
    password = getpass.getpass("ハッシュ化したいパスワードを入力してください: ")
    print(hashlib.sha256(password.encode("utf-8")).hexdigest())


if __name__ == "__main__":
    main()
