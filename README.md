# V雀 AIエンジン / Vjan AI Engine

Mortalを使った、Windows向けのCPU専用・四人打ち麻雀AIアプリのソースです。
ローカルHTTP APIと操作画面を提供します。麻雀ゲーム本体や雀士画像は含みません。

対象配布版：**1.0.1.0（CPU専用版）**。

## 内容

- `app/`：配布版と同一のGUI、HTTP API、Windowsランチャーのソース。
- `vendor/Mortal/`：使用した上流コミットの完全なソーススナップショット。上流のGit履歴は含みません。
- `tools/`：公開用にパスを一般化したモデル取得、ランタイム組み立て、検証、MSIX作成スクリプト。
- `models/`：モデル配布元、固定リビジョン、SHA-256、モデルカードとライセンス。
- `release-source/`：配布版で使用したビルド・変換スクリプトの記録。署名情報とStore固有設定は一般化しています。新規ビルドには `tools/` を使ってください。
- `docs/API.md`：APIとアプリの操作説明。
- `engine-rs/`：PythonとPyTorchを使わないRust版の推論サービス（ONNX Runtime）。1.0.1.0配布版には含まれません。ビルドと検証は [engine-rs/README.md](engine-rs/README.md) を参照してください。

## ライセンス

このプロジェクトのアプリとビルド用ソースは **AGPL-3.0-or-later** です。`LICENSE` を参照してください。
Mortalおよび各モデル・依存ライブラリの権利表記とライセンスは、それぞれ維持しています。
詳細は [THIRD_PARTY.md](THIRD_PARTY.md) を参照してください。

本公開は独立AIアプリのソース提供です。別アプリとの結合や配布全体に関する法的判断を確定するものではありません。

## ビルド（Windows x64）

必要なもの：Tcl/Tkとpipを備えたPython 3.12 x64、Rust GNUツールチェーン、MinGW-w64 GCC。
配布版はPython 3.12.14、Rust 1.98.1 GNU、PyTorch 2.11.0+cpuを使用しました。
Windows用の通常のPythonインストールを使い、venv内のPythonから実行できます。

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install --upgrade pip
rustup toolchain install stable-gnu
rustup default stable-gnu
.venv/Scripts/python.exe tools/build_runtime.py --gcc C:/msys64/mingw64/bin/gcc.exe
build/runtime/MortalLocal.exe
```

初回ビルド時に、固定バージョンのPython依存物、Cargo.lockで固定されたRust依存物、固定リビジョンのモデルを取得します。
モデルはSHA-256照合後、optimizer等を除きます。推論テンソルの全要素が元と同一であることを検証します。
学習・再量子化は行いません。実行時にネットからモデルを取得することはありません。
既存出力は上書きしないので、再ビルドは `--output build/runtime-next` のように新規ディレクトリを指定します。

`--checkpoint-dir` で取得済みの元モデルを指定できます。
`--native-library` は、同梱の上流ソースから事前ビルドした `libriichi.pyd` を指定する場合だけ使います。
GNU版libriichiには同じMinGWツールチェーンのランタイムDLLが必要です。
PyO3のPython選択は `PYO3_PYTHON` で自動設定します。

## MSIX

Windows SDKのx64ツールディレクトリを指定します。

```powershell
powershell -ExecutionPolicy Bypass -File tools/Build-Msix.ps1 -Sdk "C:/Program Files (x86)/Windows Kits/10/bin/<version>/x64"
```

出力は `dist/`。一般化したPackage Identityと代替アイコンでビルドします。
署名は任意で、必要なら自身の証明書の `-CertificateThumbprint` と対応する `-Publisher` を指定してください。
署名鍵・証明書・パスワードはこのリポジトリに含みません。公式配布版と同じ署名・Store登録やバイト単位の再現を行うものではありません。
対応ソースのZIPはMSIXの `AppData/licenses/` に同梱します。

## 検証

```powershell
build/runtime/python/python.exe tools/smoke_test.py build/runtime
```

合成入力による2モデルのCPU推論、認証あり・なしのHTTP動作を検証します。実際のユーザー牌譜は含みません。
1.0.1.0配布版では追加で14局・875回の判断、GUI起動・停止を検証しています。

## 公開範囲とプライバシー

ローカルアカウント名、個人メール、APIトークン、接続設定、証明書、秘密鍵、プレイ履歴、ログ、実行環境は公開対象外です。
上流の公開済みライセンス・著作権・貢献者表記は保持しています。
モデルの取得先は公開配布元です。モデル本体（ONNXに書き出したものを含む）、MSIX、PythonランタイムはGitに格納しません。

配布時には、このリポジトリの対応するタグ（`v1.0.1.0`）のURLをバイナリの入手場所とともに案内してください。
