# V雀 AIエンジン 1.0.1.0

Windows x64用。Python、PyTorch、Mortal V4の298k・582500モデルを同梱。
V雀の実戦モード用の独立したAIプログラムで、対局画面は含みません。

## 起動

スタートメニューから「V雀 AIエンジン」を開き、「APIを開始」を押します。
V雀側でオフラインCPU戦→実戦モードを選択します。
CPU専用の軽量版。CUDAライブラリ、開発用ヘッダー、テスト、パッケージ管理ツールを除外しています。298k・582500モデルの重みは従来版と同一です。
通信は127.0.0.1のみ。トークン認証を使用し、外部に手牌や牌譜を送信しません。

## Store識別情報

- Identity Name: Example.VjanAI
- Publisher: CN=VjanAI-Development
- PublisherDisplayName: すずなゆい
- PFN: Example.VjanAI
- Store ID: not-applicable

## 審査メモ用

runFullTrust: 同梱Python/PyTorchとWindowsネイティブMortalエンジンを実行するため。
unvirtualizedResources: 独立したV雀アプリへローカルAPIの接続先と認証トークンを通知するため。
Windows 11では共有対象を LocalAppData\MortalLocal に限定。Windows 10ではFileSystemWriteVirtualizationを無効化。
レジストリ仮想化は変更しません。接続情報はアプリ停止時に自身のトークンと一致するときだけ削除します。
これらはStoreで説明する必要のある制限付き機能です。

ストア説明文の冒頭に「麻雀ゲーム『V雀』の実戦モードで使用するAI補助ツールです。対局には別途『V雀』が必要です。」と記載してください。
審査用にはV雀側を含めた起動手順も提示してください。

## ソースとライセンス

Mortal upstream: https://github.com/Equim-chan/Mortal
使用コミット: 0cff2b52982be5b1163aa9a62fb01f03ce91e0d2
Mortal-upstream-source.zip に当該コミットのソースを収録。
VjanAI-source にランチャー、GUI、API、パッケージ作成スクリプト、推論モデル変換スクリプトを収録。
モデルのライセンスと元の説明文は298k-LICENSE、582500-LICENSEと各READMEを参照。
Pythonライブラリのライセンスファイルは同梱環境の各dist-infoにも保持。
python-packages.json は同梱Pythonパッケージ一覧です。

このMSIXはローカル作成した初版候補です。全依存物の再配布条件・対応ソースの最終監査、Store認定は未完了です。
開発用証明書で署名。Storeへのアップロード・公開は自動では行いません。
