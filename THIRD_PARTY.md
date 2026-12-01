# Third-party provenance

## Mortal

- Upstream: https://github.com/Equim-chan/Mortal
- Snapshot commit: `0cff2b52982be5b1163aa9a62fb01f03ce91e0d2`
- License: AGPL-3.0-or-later; see `vendor/Mortal/LICENSE`.
- The snapshot is unmodified and includes Rust and Python sources, build definitions, Cargo.lock and upstream documentation.
- The application loads the snapshot's `model.py`, `engine.py`, and GNU Windows build of `libriichi`.

## Rust engine (`engine-rs/`)

- Not part of the 1.0.1.0 release. It is derived from Mortal and is AGPL-3.0-or-later.
- `engine-rs/prepare.py` makes a modified copy of the snapshot's `libriichi` under `build/`: it keeps the modules the bot needs and removes the Python bindings. The script is the complete record of the modification; the copy is not stored in this repository.
- `engine-rs/src/bot.rs` restates the action selection of `libriichi`'s `MortalBatchAgent` without calling into Python.
- `engine-rs/export_onnx.py` writes the models to ONNX. The weights are unchanged; the exported files are not stored in this repository, and the model licenses below apply to them as well.
- ONNX Runtime: https://github.com/microsoft/onnxruntime (MIT), linked into the executable through the `ort` crate (https://github.com/pykeio/ort, MIT or Apache-2.0), which downloads a prebuilt library at build time.
- Other Rust crates are fixed by `engine-rs/Cargo.lock`; consult each package's license on crates.io.
- `engine-rs/fixtures/positions.jsonl` holds positions from computer-only games, generated for testing. It contains no user game records.

## Models

- 298k: https://huggingface.co/VoidShine/mortal-298k
- 582500: https://huggingface.co/Yuchen1457/mortal-582500
- Original model cards and licenses are under `models/`; fixed revisions and hashes are in `models/sources.json`.
- Only training optimizer state is removed. All inference tensors remain unchanged.
- The upstream model licenses apply independently; the repository-level license does not replace them.

## Runtime dependencies

The exact Python package inventory of the CPU release is in `docs/python-packages-1.0.1.0.json` and `requirements-cpu.txt`.
Third-party license metadata is retained in built Python runtimes. Rust dependencies are fixed by the upstream Cargo.lock.

- Python: https://github.com/python/cpython (PSF license and bundled component notices)
- PyTorch: https://github.com/pytorch/pytorch (BSD-style license and third-party notices)
- NumPy: https://github.com/numpy/numpy (BSD-style license and bundled numerical library notices)
- Rust crates: consult each package's license/source identified in Cargo.lock and crates.io.
- MinGW-w64/GCC runtime: https://www.mingw-w64.org/ and https://gcc.gnu.org/ ; GCC Runtime Library Exception and applicable runtime notices.

Compiler/runtime binaries are not stored in this repository. When redistributing them, retain their own applicable license notices and source obligations.

## Publication changes

`app/app.py`, `app/backend.py` and `app/launcher.c` match the 1.0.1.0 application source.
The public build scripts replace machine-specific build layout assumptions with arguments and source-based setup.
Signing certificate identifiers and Store identity values were removed or replaced with generic development values.
Original application artwork is replaced with generated neutral build icons. No secret signing material is needed to modify or run the application.
