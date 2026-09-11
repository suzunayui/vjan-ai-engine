"""Download public checkpoints and export unchanged inference tensors. AGPL-3.0-or-later."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import urllib.request

ROOT = Path(__file__).resolve().parents[1]

def prepare(output, checkpoint_dir=None):
    import torch
    output.mkdir(parents=True, exist_ok=True)
    sources = json.loads((ROOT / 'models/sources.json').read_text())
    manifest = {}
    for name, info in sources.items():
        original = (checkpoint_dir or ROOT / '.cache/models') / info['original_file']
        if not original.exists():
            original.parent.mkdir(parents=True, exist_ok=True)
            url = info['repository'] + '/resolve/' + info['revision'] + '/' + info['original_file']
            urllib.request.urlretrieve(url, original)
        if hashlib.sha256(original.read_bytes()).hexdigest() != info['original_sha256']:
            raise ValueError('Checkpoint hash mismatch: ' + name)
        state = torch.load(original, weights_only=True, map_location='cpu')
        compact = {key: state[key] for key in ('mortal', 'current_dqn', 'config', 'steps')}
        target = output / info['inference']['file']
        torch.save(compact, target)
        check = torch.load(target, weights_only=True, map_location='cpu')
        for key in ('mortal', 'current_dqn'):
            assert state[key].keys() == check[key].keys()
            assert all(torch.equal(t, check[key][k]) for k, t in state[key].items())
        manifest[name] = {'file': target.name, 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print('MODEL_TENSORS_VERIFIED: both original checkpoints')

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'build/runtime/models')
    parser.add_argument('--checkpoint-dir', type=Path)
    args = parser.parse_args()
    prepare(args.output, args.checkpoint_dir)
