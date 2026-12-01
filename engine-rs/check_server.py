"""Starts the Rust engine's HTTP server on a spare port and checks it answers like the
Python service: the three endpoints, the token, and the refusals.

    python engine-rs/check_server.py [--engine <mortal-engine>] [--models build/onnx]
"""
import argparse
import json
import secrets
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BINARY = "mortal-engine.exe" if sys.platform == "win32" else "mortal-engine"
PORT = 17899


def call(method, path, token=None, body=None, origin=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if origin:
        headers["Origin"] = origin
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", type=Path, default=ROOT / "build/engine-rs/release" / BINARY)
    parser.add_argument("--models", type=Path, default=ROOT / "build/onnx")
    parser.add_argument("--positions", type=Path, default=ROOT / "engine-rs/fixtures/positions.jsonl")
    args = parser.parse_args()

    first = args.positions.open(encoding="utf-8").readline()
    request = {**json.loads(first), "model": "298k"}
    # What the same build answers from the command line, to hold the HTTP replies against.
    told = subprocess.run([str(args.engine), "eval", "--models", str(args.models), "--model", "298k"],
                          input=first, capture_output=True, text=True, encoding="utf-8", check=True)
    expected = json.loads(told.stdout)

    token = secrets.token_urlsafe(32)
    with tempfile.TemporaryDirectory() as folder:
        token_file = Path(folder) / "token"
        token_file.write_text(token)
        server = subprocess.Popen(
            [str(args.engine), "serve", "--models", str(args.models),
             "--token-file", str(token_file), "--port", str(PORT)],
            stdout=subprocess.PIPE, text=True)
        try:
            assert server.stdout.readline().startswith("MORTAL_LOCAL_READY"), "the server did not start"
            checks = {
                "status": call("GET", "/v1/status", token),
                "decide": call("POST", "/v1/decide", token, request),
                "analyze": call("POST", "/v1/analyze", token, request),
                "no token": call("GET", "/v1/status"),
                "wrong token": call("GET", "/v1/status", "x" * 43),
                "browser origin": call("GET", "/v1/status", token, origin="https://example.com"),
                "unknown model": call("POST", "/v1/decide", token, {**request, "model": "nope"}),
                "bad seat": call("POST", "/v1/decide", token, {**request, "seat": 4}),
                "short history": call("POST", "/v1/decide", token, {**request, "events": request["events"][:2]}),
                "unknown path": call("POST", "/v1/sessions", token, {}),
                "not an object": call("POST", "/v1/decide", token, [1, 2]),
            }
            wanted = {"status": 200, "decide": 200, "analyze": 200, "no token": 401, "wrong token": 401,
                      "browser origin": 403, "unknown model": 400, "bad seat": 400, "short history": 400,
                      "unknown path": 404, "not an object": 400}
            failed = False
            for name, (status, body) in checks.items():
                good = status == wanted[name]
                failed |= not good
                print("ok  " if good else "FAIL", name, status, json.dumps(body, ensure_ascii=False)[:150])
            same = checks["decide"][1] == expected["decide"] and checks["analyze"][1] == expected["analyze"]
            print("ok  " if same else "FAIL", "HTTP replies match the command-line results")
            raise SystemExit(1 if failed or not same else 0)
        finally:
            server.kill()


if __name__ == "__main__":
    main()
