"""Local Mortal checkpoint evaluation; dependencies live under .validation/Mortal."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / '.validation/Mortal'
os.environ.setdefault('RAYON_NUM_THREADS', '8')
_dll = os.add_dll_directory(str(WORK / 'toolchain/mingw64/bin')) if os.name == 'nt' else None
sys.path.insert(0, str(WORK / 'upstream/mortal'))
import numpy as np
import torch
from model import Brain, DQN
from engine import MortalEngine
from libriichi.arena import OneVsThree
from libriichi.stat import Stat

HASHES = {'298k': 'bfb3a6c072aa0bfd4171a9cdc77cb6c02ae42cde920843f9e5784394f23447d8',
          '582500': '738e0d6e3c0ce9671629554ad39abd147d2ffbac676e80b194c83f2acc0fea20'}
torch.set_num_threads(4)
torch.backends.cudnn.benchmark = False

class Engine(MortalEngine):
    def __init__(self, name, device):
        checkpoint = WORK / f'models/mortal_{name}.pth'
        assert hashlib.sha256(checkpoint.read_bytes()).hexdigest() == HASHES[name]
        state = torch.load(checkpoint, weights_only=True, map_location='cpu')
        cfg = state['config']
        brain = Brain(version=cfg['control']['version'], **cfg['resnet'])
        dqn = DQN(version=cfg['control']['version'])
        brain.load_state_dict(state['mortal'], strict=True)
        dqn.load_state_dict(state['current_dqn'], strict=True)
        super().__init__(brain, dqn, False, 4, device=torch.device(device),
                         enable_amp=device.startswith('cuda'),
                         enable_rule_based_agari_guard=True, name=name)
        self.samples = []

    def react_batch(self, obs, masks, invisible_obs):
        if len(self.samples) < 128:
            self.samples.extend((np.array(o), np.array(m)) for o, m in zip(obs[:4], masks[:4]))
        return super().react_batch(obs, masks, invisible_obs)

def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')

def match(args):
    out = WORK / 'results' / args.run
    out.mkdir(parents=True, exist_ok=True)
    a = Engine(args.challenger, args.device)
    b = Engine('582500' if args.challenger == '298k' else '298k', args.device)
    results = []
    started = time.perf_counter()
    for offset in range(0, args.seeds, args.batch):
        count = min(args.batch, args.seeds-offset)
        folder = out / f'logs-{offset:04d}'
        if folder.exists():
            raise RuntimeError(f'Refusing to mix with previous logs: {folder}')
        tick = time.perf_counter()
        ranks = OneVsThree(disable_progress_bar=True, log_dir=str(folder)).py_vs_py(
            challenger=a, champion=b, seed_start=(args.start+offset, 20260911), seed_count=count)
        records = []
        for file in sorted(folder.glob('*.json.gz')):
            log = gzip.open(file, 'rt', encoding='utf-8').read()
            events = [json.loads(line) for line in log.splitlines()]
            seat = events[0]['names'].index(args.challenger)
            stat = Stat.from_log(log, seat)
            records.append({'seed': events[0]['seed'][0], 'seat': seat,
                            'rank': stat.avg_rank, 'point': stat.avg_point_per_game})
        results.extend(records)
        save(out/'result.json', {'args': vars(args), 'gpu': torch.cuda.get_device_name(a.device),
             'torch': torch.__version__, 'elapsed_s': time.perf_counter()-started,
             'games': results})
        print(json.dumps({'completed':len(results), 'rank_counts':ranks,
                          'batch_seconds':time.perf_counter()-tick}), flush=True)
    np.savez(WORK/'results'/f'samples-{args.run}.npz',
             obs=np.stack([s[0] for s in a.samples]), masks=np.stack([s[1] for s in a.samples]))

def speed(args):
    samples = np.load(args.samples)
    results=[]
    devices=['cuda:0', 'cuda:1', 'cpu']
    names=list(HASHES)
    if args.reverse:
        devices.reverse(); names.reverse()
    for device in devices:
        for name in names:
            engine=Engine(name, device)
            if device.startswith('cuda'):
                torch.cuda.reset_peak_memory_stats(engine.device)
            def sync():
                if device.startswith('cuda'): torch.cuda.synchronize(engine.device)
            for i in range(15):
                idx=i%len(samples['obs'])
                engine.react_batch(samples['obs'][idx:idx+1], samples['masks'][idx:idx+1], None)
            sync()
            times=[]
            for i in range(100):
                idx=i%len(samples['obs'])
                sync(); tick=time.perf_counter()
                engine.react_batch(samples['obs'][idx:idx+1], samples['masks'][idx:idx+1], None)
                sync(); times.append((time.perf_counter()-tick)*1000)
            row={'model':name,'device':device,'median_ms':float(np.median(times)),
                 'p95_ms':float(np.percentile(times,95)), 'mean_ms':float(np.mean(times)),
                 'peak_allocated_MiB':torch.cuda.max_memory_allocated(engine.device)/2**20 if device.startswith('cuda') else None}
            results.append(row); print(json.dumps(row),flush=True)
            del engine
            if device.startswith('cuda'): torch.cuda.empty_cache()
    save(WORK/('results/speed-reverse.json' if args.reverse else 'results/speed.json'),
         {'samples':args.samples, 'torch':torch.__version__, 'results':results})

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest='mode', required=True)
    p=sub.add_parser('match')
    p.add_argument('--challenger',choices=list(HASHES),required=True)
    p.add_argument('--device',default='cuda:0')
    p.add_argument('--seeds',type=int,default=256)
    p.add_argument('--batch',type=int,default=32)
    p.add_argument('--start',type=int,default=60000)
    p.add_argument('--run',required=True)
    p=sub.add_parser('speed'); p.add_argument('--samples',required=True)
    p.add_argument('--reverse', action='store_true')
    args=parser.parse_args()
    match(args) if args.mode=='match' else speed(args)
