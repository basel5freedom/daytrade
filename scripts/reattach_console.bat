@echo off
REM RDP接続を切断する前に実行するバッチファイル。
REM 現在のRDPセッションを「コンソール」に付け替えることで、切断後もセッションが
REM 「ローカルでログインしている対話可能な状態」のまま残るようにする。
REM これにより、auto_login_kabu.py等のキーボード自動化がRDP切断後も動作し続ける。
REM
REM 参考: https://learn.microsoft.com/answers/questions/4258972/
REM
REM **重要**: 「管理者として実行」で実行すること（右クリック→管理者として実行）。
REM 実行すると、その場でRDP接続が切断されます（正常な動作です）。切断後はローカルの
REM 画面（もし物理モニタがあれば）にサインイン後のデスクトップが表示された状態になります。
REM
REM 使い方: このファイルをエクスプローラーで右クリック→「管理者として実行」
REM         （RDP接続を終える直前、他の作業がすべて終わった後に実行してください）

echo 現在のセッション一覧:
query user

echo.
echo 自分のセッションをコンソールに付け替えます...
for /f "skip=1 tokens=3" %%s in ('query user %USERNAME%') do (
    echo セッションID: %%s
    %windir%\System32\tscon.exe %%s /dest:console
)

echo 完了しました（このウィンドウはRDP切断とともに閉じます）。
