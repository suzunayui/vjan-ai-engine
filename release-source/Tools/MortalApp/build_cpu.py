"""Assemble a fresh CPU-only runtime; retain weights, licenses and Python sources."""
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[2]
source = root / 'Release/MortalLocal'
dest = root / 'Release/MortalLocalCPU-1.0.1.0'
if dest.exists():
    raise SystemExit(f'Refusing to overwrite existing runtime: {dest}')
dest.mkdir(parents=True)

def ignored(directory, names):
    return [n for n in names if n == '__pycache__' or n.endswith(('.pyc', '.pdb'))]

for name in ('models', 'native', 'vendor', 'licenses'):
    shutil.copytree(source / name, dest / name, ignore=ignored)
for name in ('app.py', 'backend.py', 'README.md'):
    shutil.copy2(root / 'Tools/MortalApp' / name, dest / name)
shutil.copy2(source / 'MortalLocal.exe', dest)
py = dest / 'python'
py.mkdir()
for entry in (source / 'python').iterdir():
    if entry.name in ('include', 'libs', 'Scripts'):
        continue
    if entry.is_file():
        shutil.copy2(entry, py)
    else:
        def python_ignore(directory, names):
            return ignored(directory, names) + [n for n in names if n in ('site-packages', 'test', 'tests', 'idlelib', 'ensurepip')]
        shutil.copytree(entry, py / entry.name, ignore=python_ignore)
packages = py / 'Lib/site-packages'
subprocess.run([sys.executable, '-m', 'pip', 'install', '--target', str(packages),
                '--no-compile', '--only-binary=:all:', '--index-url',
                'https://download.pytorch.org/whl/cpu', 'torch==2.11.0+cpu', 'numpy==2.4.3'], check=True)
# Remove development/test assets only. Keep runtime Python modules and license metadata.
targets = [packages / 'torch/include', packages / 'torch/share', packages / 'bin']
targets += [p for p in packages.rglob('*') if p.is_dir() and p.name in ('tests', '__pycache__')]
for target in sorted(targets, key=lambda p: len(p.parts), reverse=True):
    resolved = target.resolve()
    if not resolved.is_relative_to(dest.resolve()):
        raise RuntimeError(f'Unsafe prune path: {resolved}')
    if target.exists():
        shutil.rmtree(target)
subprocess.run([str(py / 'python.exe'), '-c',
                'import torch,numpy,tkinter; assert torch.version.cuda is None; print(torch.__version__,numpy.__version__)'], check=True)
print(f'CPU_RUNTIME_READY {dest}', flush=True)
