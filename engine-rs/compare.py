"""Compares the Rust engine with the Python service on the same positions.

    python   run the Python service (production code path) over a corpus
    diff     compare two result files position by position
    measure  run a command and report its wall time and peak memory

`python` runs inside the built runtime (`--runtime`, by default `build/runtime`), with its
own Python: `build/runtime/python/python.exe engine-rs/compare.py python ...`. `measure`
needs psutil. Result files hold one JSON object per
corpus line: `decide`, `analyze`, `raw` (the reaction with its Q values) and `decide_ms`.
"""
import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_python(args):
    sys.path.insert(0, str(args.runtime.resolve()))
    started = time.perf_counter()
    from backend import Service
    service = Service("cpu")
    # One thread unless told otherwise, as the engine is run next to a game server.
    service.torch.backends.nnpack.set_flags(False)
    service.torch.set_num_threads(args.threads)
    for name in ("298k", "582500"):
        service.engine(name)
    from libriichi.mjai import Bot
    print(f"loaded in {(time.perf_counter() - started) * 1000:.0f} ms", file=sys.stderr)

    def raw(request):
        """The reaction with its metadata, which the service drops or reduces."""
        bot = Bot(service.engine(request["model"]), request["seat"])
        reaction = None
        events = request["events"]
        for index, event in enumerate(events):
            event = dict(event)
            event["can_act"] = index == len(events) - 1
            reaction = bot.react(json.dumps(event))
        result = json.loads(reaction or '{"type":"none"}')
        if result.get("type") == "reach":
            result = json.loads(bot.react(json.dumps({"type": "reach", "actor": request["seat"]})) or '{"type":"none"}')
        return result

    with open(args.corpus, encoding="utf-8") as corpus, open(args.out, "w", encoding="utf-8", newline="\n") as out:
        for line in corpus:
            if not line.strip():
                continue
            request = json.loads(line)
            request["model"] = args.model
            started = time.perf_counter()
            try:
                decide = service.dispatch("POST", "/v1/decide", request)
            except Exception as error:  # the service reports these as HTTP 400
                out.write(json.dumps({"error": str(error)}) + "\n")
                continue
            decide_ms = (time.perf_counter() - started) * 1000
            record = {"decide": decide, "decide_ms": decide_ms,
                      "analyze": service.dispatch("POST", "/v1/analyze", request), "raw": raw(request)}
            out.write(json.dumps(record, ensure_ascii=False) + "\n")


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * fraction))]


def run_diff(args):
    left = [json.loads(line) for line in open(args.left, encoding="utf-8")]
    right = [json.loads(line) for line in open(args.right, encoding="utf-8")]
    assert len(left) == len(right), f"{len(left)} vs {len(right)} positions"
    kinds, different, errors = {}, [], 0
    worst_q, worst_gap = 0.0, None
    for index, (a, b) in enumerate(zip(left, right)):
        if "error" in a or "error" in b:
            errors += 1
            if ("error" in a) != ("error" in b):
                different.append((index, "error on one side only", a.get("error"), b.get("error")))
            continue
        kind = a["decide"]["action"]["type"]
        kinds[kind] = kinds.get(kind, 0) + 1
        if a["decide"] != b["decide"]:
            qa = a["raw"].get("meta", {}).get("q_values", [])
            margin = (sorted(qa)[-1] - sorted(qa)[-2]) if len(qa) > 1 else None
            different.append((index, "decide", a["decide"]["action"], b["decide"]["action"], margin))
        ca, cb = a["analyze"]["candidates"], b["analyze"]["candidates"]
        if a["analyze"]["preferred_action"] != b["analyze"]["preferred_action"] or [c["pai"] for c in ca] != [c["pai"] for c in cb]:
            if not any(d[0] == index for d in different):
                different.append((index, "analyze order", [c["pai"] for c in ca][:3], [c["pai"] for c in cb][:3]))
        ma, mb = a["raw"].get("meta", {}), b["raw"].get("meta", {})
        for key in ("mask_bits", "shanten", "at_furiten"):
            if ma.get(key) != mb.get(key):
                different.append((index, key, ma.get(key), mb.get(key)))
        metas = [(ma, mb)]
        if ma.get("kan_select") and mb.get("kan_select"):
            metas.append((ma["kan_select"], mb["kan_select"]))
        for x, y in metas:
            qa, qb = x.get("q_values", []), y.get("q_values", [])
            if len(qa) != len(qb):
                different.append((index, "q length", len(qa), len(qb)))
                continue
            for u, v in zip(qa, qb):
                if abs(u - v) > worst_q:
                    worst_q, worst_gap = abs(u - v), index
    total = len(left)
    summary = {
        "positions": total, "errors": errors, "decisions_by_type": kinds,
        "positions_with_any_difference": len({d[0] for d in different}),
        "max_abs_q_difference": worst_q, "at_position": worst_gap,
        "decide_ms": {
            name: {"median": round(statistics.median(times), 2), "mean": round(statistics.fmean(times), 2),
                   "p95": round(percentile(times, 0.95), 2)}
            for name, times in (("left", [r["decide_ms"] for r in left if "decide_ms" in r]),
                                ("right", [r["decide_ms"] for r in right if "decide_ms" in r]))
        },
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for row in different[:20]:
        print("DIFFERENT", json.dumps(row, ensure_ascii=False))


def run_measure(args):
    import psutil

    stdin = open(args.stdin, "rb") if args.stdin else subprocess.DEVNULL
    stdout = open(args.stdout, "wb") if args.stdout else subprocess.DEVNULL
    started = time.perf_counter()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    process = subprocess.Popen(command, stdin=stdin, stdout=stdout)
    watched = psutil.Process(process.pid)
    peak = 0
    while process.poll() is None:
        try:
            # A virtual environment's python.exe is a launcher: count its children too.
            family = [watched] + watched.children(recursive=True)
            peak = max(peak, sum(member.memory_info().rss for member in family))
        except psutil.Error:
            break
        time.sleep(0.02)
    print(json.dumps({"exit": process.returncode, "seconds": round(time.perf_counter() - started, 2),
                      "peak_memory_mb": round(peak / 1048576, 1)}))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="mode", required=True)
    python = commands.add_parser("python")
    python.add_argument("--model", required=True)
    python.add_argument("--corpus", required=True)
    python.add_argument("--out", required=True)
    python.add_argument("--threads", type=int, default=1)
    python.add_argument("--runtime", type=Path, default=ROOT / "build/runtime")
    python.set_defaults(run=run_python)
    diff = commands.add_parser("diff")
    diff.add_argument("left")
    diff.add_argument("right")
    diff.set_defaults(run=run_diff)
    measure = commands.add_parser("measure")
    measure.add_argument("--stdin")
    measure.add_argument("--stdout")
    measure.add_argument("command", nargs=argparse.REMAINDER)
    measure.set_defaults(run=run_measure)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
