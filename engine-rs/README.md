# mortal-engine（Python を使わない Mortal の推論サービス）

Mortal の推論サービスを、Python と PyTorch なしで動かす Rust 版です。`app/backend.py` と同じ `/v1/status`・`/v1/decide`・`/v1/analyze` に、同じ形式で答えます。

**1.0.1.0 配布版（MSIX）には含まれていません。** 配布版は `app/` の Python 版のままです。操作画面はなく、HTTP サービスだけです。

測定結果は [REPORT.md](REPORT.md) を参照してください。

## しくみ

Mortal はもともと、麻雀の処理（卓の状態、mjai の解釈、局面の数値化）を Rust の `libriichi` で行い、ニューラルネットの計算だけを Python の PyTorch に任せています。この版では次のように置き換えています。

| 役割 | Python 版 | この版 |
|---|---|---|
| 卓の状態と局面の数値化 | `libriichi`（Rust、Python 連携つき） | 同じ `libriichi` から Python 連携だけを外したもの |
| ニューラルネットの計算 | PyTorch（`model.py`、`engine.py`） | ONNX に書き出したモデルを ONNX Runtime で実行（`src/model.rs`） |
| 行動番号から mjai の行動への変換 | `libriichi` の `MortalBatchAgent`（Python を呼ぶ） | 同じ処理を Python 呼び出しなしで書いたもの（`src/bot.rs`） |
| 要求の検査と応答 | `backend.py` の `dispatch` | `src/service.rs` |
| HTTP、トークン、同時実行の上限 | `backend.py` の HTTP サーバー | `src/main.rs` |

麻雀の処理と特徴量の作り方には手を入れていません。和了を見逃さないためのガード（`enable_rule_based_agari_guard`）は Python 版と同じく有効、打牌候補が1つのときの省略（`enable_quick_eval`）は同じく無効です。

続きものの対局用の `/v1/sessions` は実装していません。

## ライセンス

このフォルダのコードは Mortal（AGPL-3.0-or-later）から派生しているので、同じ AGPL-3.0-or-later です。`prepare.py` が作る `libriichi` のコピーは Mortal のソースを変更したもので、変更内容は `prepare.py` がすべてです。モデルにはそれぞれの配布条件があります（`models/`）。依存物は [THIRD_PARTY.md](../THIRD_PARTY.md) を参照してください。

## ビルド

Rust（stable、2024 edition に対応した版）が必要です。MSVC 版・GNU 版のどちらでも構いません。

1. Python 連携を外した `libriichi` を作ります。`vendor/Mortal/libriichi` から `build/libriichi-nopy/` を生成します。

   ```powershell
   python engine-rs/prepare.py
   ```

2. ビルドします。ONNX Runtime はビルド時に取得され、実行ファイルに組み込まれます。

   ```powershell
   cargo build --release --locked --manifest-path engine-rs/Cargo.toml --target-dir build/engine-rs
   ```

3. モデルを ONNX に書き出します。書き出しには Python 版のランタイム（`tools/build_runtime.py` で作る `build/runtime`）と、`requirements-export.txt` のパッケージが必要です。動かすときには不要です。

   ```powershell
   python -m venv build/export-venv
   build/export-venv/Scripts/python.exe -m pip install -r requirements-cpu.txt -r engine-rs/requirements-export.txt
   build/export-venv/Scripts/python.exe engine-rs/export_onnx.py
   ```

   `build/onnx/` に `mortal_298k.onnx` と `mortal_582500.onnx` ができ、PyTorch と出力が一致するかの確認結果が `export.json` に残ります。重みは変えません。

できた実行ファイルと ONNX のモデル2つだけで動きます。

## 使い方

```text
mortal-engine serve --models <フォルダ> --token-file <ファイル> [--port 17865] [--threads 1] [--max-inflight 2]
mortal-engine eval  --models <フォルダ> --model 298k [--threads 1] < positions.jsonl > results.jsonl
```

`serve` は `127.0.0.1` で待ち受けます。要求には `Authorization: Bearer <トークン>` が必要で、`Origin` 付きの要求（ブラウザーから直接）は拒否します。同時に受ける推論が上限を超えると 429 を返します。

`eval` は比較用です。`{"seat", "events"}` を1行ずつ読み、判断・候補・評価値・所要時間を1行ずつ書きます。`events` は、その席から見える情報だけの、局の最初からの mjai 履歴です。

## 検証

`fixtures/positions.jsonl` は、CPU 同士の対局から取った 41 局面です。実際のユーザーの牌譜は含みません。

```powershell
python engine-rs/check_server.py
```

HTTP サーバーを起動し、3つの要求と拒否の動きを確かめます。

Python 版と突き合わせるには `compare.py` を使います。

| コマンド | 内容 |
|---|---|
| `compare.py python` | Python 版のサービスで同じ局面を処理する（`build/runtime` の Python で実行） |
| `compare.py diff` | 2つの結果を局面ごとに突き合わせる（判断、候補の並び、評価値の差、所要時間） |
| `compare.py measure` | コマンドの所要時間と最大メモリを測る（psutil が必要） |

```powershell
build/runtime/python/python.exe engine-rs/compare.py python --model 298k --corpus engine-rs/fixtures/positions.jsonl --out build/py-298k.jsonl
build/engine-rs/release/mortal-engine.exe eval --models build/onnx --model 298k < engine-rs/fixtures/positions.jsonl > build/rs-298k.jsonl
python engine-rs/compare.py diff build/py-298k.jsonl build/rs-298k.jsonl
```
