"""Build the standalone CPU runtime from this source tree. AGPL-3.0-or-later."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'build/runtime')
    parser.add_argument('--gcc', default='gcc')
    parser.add_argument('--cargo', default='cargo')
    parser.add_argument('--checkpoint-dir', type=Path)
    parser.add_argument('--native-library', type=Path, help='Optional prebuilt libriichi.pyd from the pinned upstream source')
    args = parser.parse_args()
    dest = args.output.resolve()
    if dest.exists():
        raise SystemExit('Use a new output directory; existing runtimes are never overwritten.')
    dest.mkdir(parents=True)
    for name in ('vendor', 'native', 'models', 'licenses'):
        (dest / name).mkdir()
    for name in ('app.py', 'backend.py'):
        shutil.copy2(ROOT / 'app' / name, dest)
    shutil.copy2(ROOT / 'README.md', dest)
    shutil.copy2(ROOT / 'LICENSE', dest / 'licenses/VjanAI-LICENSE')
    shutil.copytree(ROOT / 'models', dest / 'licenses/models')
    shutil.copy2(ROOT / 'vendor/Mortal/LICENSE', dest / 'licenses/Mortal-LICENSE')
    for name in ('model.py', 'engine.py'):
        shutil.copy2(ROOT / 'vendor/Mortal/mortal' / name, dest / 'vendor')
    # Copy Python with Tcl/Tk, but without the host's installed packages or tooling.
    def ignore(directory, names):
        return [n for n in names if n in ('site-packages', '__pycache__', 'test', 'tests', 'idlelib', 'ensurepip') or n.endswith(('.pyc', '.pdb'))]
    py = dest / 'python'
    py.mkdir()
    for entry in Path(sys.base_prefix).iterdir():
        if entry.name in ('include', 'libs', 'Scripts', 'Doc', 'Tools'):
            continue
        if entry.is_dir():
            shutil.copytree(entry, py / entry.name, ignore=ignore)
        else:
            shutil.copy2(entry, py)
    packages = py / 'Lib/site-packages'
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--no-compile', '--only-binary=:all:',
                    '--target', str(packages), '-r', str(ROOT / 'requirements-cpu.txt')], check=True)
    targets = [packages / 'torch/include', packages / 'torch/share', packages / 'bin']
    targets += [p for p in packages.rglob('*') if p.is_dir() and p.name in ('tests', '__pycache__')]
    for target in sorted(targets, key=lambda p: len(p.parts), reverse=True):
        if not target.resolve().is_relative_to(dest):
            raise ValueError('Unsafe prune path')
        if target.exists():
            shutil.rmtree(target)
    gcc = Path(shutil.which(args.gcc) or args.gcc).resolve()
    native = args.native_library
    if native is None:
        env = os.environ.copy()
        env['PYO3_PYTHON'] = sys.executable
        env['PATH'] = str(gcc.parent) + os.pathsep + env.get('PATH', '')
        env['CARGO_TARGET_DIR'] = str(ROOT / 'build/cargo-target')
        subprocess.run([args.cargo, 'build', '--locked', '-p', 'libriichi', '--lib', '--release',
                        '--target', 'x86_64-pc-windows-gnu'], cwd=ROOT / 'vendor/Mortal', env=env, check=True)
        native = ROOT / 'build/cargo-target/x86_64-pc-windows-gnu/release/riichi.dll'
    shutil.copy2(native, dest / 'vendor/libriichi.pyd')
    for name in ('libgcc_s_seh-1.dll', 'libwinpthread-1.dll'):
        shutil.copy2(gcc.parent / name, dest / 'native')
    subprocess.run([str(gcc), str(ROOT / 'app/launcher.c'), '-o', str(dest / 'MortalLocal.exe'),
                    '-municode', '-mwindows', '-O2', '-Wall'], check=True)
    command = [str(py / 'python.exe'), str(ROOT / 'tools/prepare_models.py'), '--output', str(dest / 'models')]
    if args.checkpoint_dir:
        command += ['--checkpoint-dir', str(args.checkpoint_dir)]
    subprocess.run(command, check=True)
    subprocess.run([str(py / 'python.exe'), str(ROOT / 'tools/smoke_test.py'), str(dest)], check=True)
    print('RUNTIME_READY', dest)

if __name__ == '__main__':
    main()
