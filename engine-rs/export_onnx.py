"""Exports the two Mortal models to ONNX and checks the result against PyTorch.

The network (Brain) and the value head (DQN) are exported as one graph that takes the
observation and the legal-action mask and returns the masked Q values, which is exactly
what MortalEngine.react_batch computes before it picks the best action.

Needs the built runtime (`tools/build_runtime.py`) for the models and `model.py`, and the
packages in `requirements-export.txt` next to PyTorch.

    python engine-rs/export_onnx.py [--runtime build/runtime] [--output build/onnx]
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--runtime", type=Path, default=ROOT / "build/runtime")
parser.add_argument("--output", type=Path, default=ROOT / "build/onnx")
arguments = parser.parse_args()
APP, OUT = arguments.runtime.resolve(), arguments.output.resolve()
sys.path.insert(0, str(APP / "vendor"))
from model import Brain, DQN  # noqa: E402


class Policy(torch.nn.Module):
    def __init__(self, brain, dqn):
        super().__init__()
        self.brain, self.dqn = brain, dqn

    def forward(self, obs, mask):
        return self.dqn(self.brain(obs), mask)


def load(name):
    entry = json.loads((APP / "models/manifest.json").read_text())[name]
    path = APP / "models" / entry["file"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"], "model hash mismatch"
    state = torch.load(path, weights_only=True, map_location="cpu")
    brain = Brain(version=4, **state["config"]["resnet"])
    dqn = DQN(version=4)
    brain.load_state_dict(state["mortal"], strict=True)
    dqn.load_state_dict(state["current_dqn"], strict=True)
    return Policy(brain, dqn).eval()


def sample(batch, generator):
    """Random inputs shaped like real ones: sparse 0/1 planes and a mask with a few legal actions."""
    obs = (torch.rand(batch, 1012, 34, generator=generator) < 0.08).float()
    mask = torch.rand(batch, 46, generator=generator) < 0.25
    mask[:, 45] = True
    return obs, mask


def main():
    import onnxruntime

    OUT.mkdir(parents=True, exist_ok=True)
    generator = torch.Generator().manual_seed(1)
    report = {}
    for name in ("298k", "582500"):
        policy = load(name)
        obs, mask = sample(2, generator)
        target = OUT / f"mortal_{name}.onnx"
        with torch.inference_mode():
            torch.onnx.export(
                policy, (obs, mask), str(target), dynamo=False, opset_version=18,
                input_names=["obs", "mask"], output_names=["q"],
                dynamic_axes={"obs": {0: "batch"}, "mask": {0: "batch"}, "q": {0: "batch"}},
            )
        session = onnxruntime.InferenceSession(str(target), providers=["CPUExecutionProvider"])
        worst = 0.0
        same_choice = 0
        total = 0
        for batch in (1, 2, 7, 64):
            obs, mask = sample(batch, generator)
            with torch.inference_mode():
                expected = policy(obs, mask).numpy()
            actual = session.run(["q"], {"obs": obs.numpy(), "mask": mask.numpy()})[0]
            legal = mask.numpy()
            assert np.array_equal(np.isneginf(expected), ~legal) and np.array_equal(np.isneginf(actual), ~legal)
            worst = max(worst, float(np.abs(expected[legal] - actual[legal]).max()))
            same_choice += int((expected.argmax(-1) == actual.argmax(-1)).sum())
            total += batch
        report[name] = {
            "file": target.name, "bytes": target.stat().st_size,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "max_abs_q_difference": worst, "same_best_action": f"{same_choice}/{total}",
        }
        print(name, json.dumps(report[name]))
    (OUT / "export.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
