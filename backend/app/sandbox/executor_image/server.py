"""Tiny exec server living inside the sandbox container. Stdlib only.

POST /exec  {"code": str, "df_path": str, "timeout_s": float}
GET  /health

Each execution runs in a fresh subprocess (own process group) with rlimits;
the parent kills the whole group on timeout. The container itself has no
network and a read-only /data mount, so isolation layers stack.
"""

import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

MAX_STDOUT = 64 * 1024

RUNNER_TEMPLATE = r'''
import json, math, resource, sys

# CPU cap protects against busy loops; real-memory caps come from the
# container cgroup (RLIMIT_AS would fight polars' virtual-memory arenas).
resource.setrlimit(resource.RLIMIT_CPU, (12, 12))

import polars as pl

with open(sys.argv[1]) as f:
    payload = json.load(f)

df = pl.read_parquet(payload["df_path"])

def _clean(v, depth=0):
    if depth > 6:
        return str(v)
    if isinstance(v, dict):
        return {str(k): _clean(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x, depth + 1) for x in v[:1000]]
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, (int, str, bool)) or v is None:
        return v
    if isinstance(v, pl.DataFrame):
        return {"columns": v.columns, "rows": _clean(v.head(50).to_dicts(), depth + 1)}
    if isinstance(v, pl.Series):
        return _clean(v.head(1000).to_list(), depth + 1)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if hasattr(v, "item"):
        try:
            return _clean(v.item(), depth + 1)
        except Exception:
            pass
    return str(v)

scope = {"pl": pl, "df": df, "result": None, "chart": None}
exec(compile(payload["code"], "<analysis>", "exec"), scope)

out = {"result": _clean(scope.get("result")), "chart": _clean(scope.get("chart"))}
sys.stdout.flush()
with open(sys.argv[2], "w") as f:
    json.dump(out, f, default=str)
'''


def run_code(code: str, df_path: str, timeout_s: float) -> dict:
    start = time.monotonic()
    workdir = tempfile.mkdtemp(dir="/work")
    payload_path = os.path.join(workdir, "payload.json")
    out_path = os.path.join(workdir, "out.json")
    runner_path = os.path.join(workdir, "runner.py")
    with open(payload_path, "w") as f:
        json.dump({"code": code, "df_path": df_path}, f)
    with open(runner_path, "w") as f:
        f.write(RUNNER_TEMPLATE)

    proc = subprocess.Popen(
        [sys.executable, runner_path, payload_path, out_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,  # own process group so we can kill children too
        cwd=workdir,
    )
    timed_out = False
    try:
        stdout, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        stdout, _ = proc.communicate()

    duration_ms = int((time.monotonic() - start) * 1000)
    stdout_text = (stdout or b"")[:MAX_STDOUT].decode("utf-8", errors="replace")

    if timed_out:
        return {
            "ok": False, "timed_out": True, "duration_ms": duration_ms,
            "stdout": stdout_text, "error": f"Execution exceeded {timeout_s}s and was killed.",
        }
    if proc.returncode != 0:
        return {
            "ok": False, "timed_out": False, "duration_ms": duration_ms,
            "stdout": stdout_text,
            "error": stdout_text[-4000:] or f"process exited with code {proc.returncode}",
        }
    try:
        with open(out_path) as f:
            out = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        return {
            "ok": False, "timed_out": False, "duration_ms": duration_ms,
            "stdout": stdout_text, "error": f"could not read result: {e}",
        }
    return {
        "ok": True, "timed_out": False, "duration_ms": duration_ms,
        "stdout": stdout_text, "result": out.get("result"), "chart": out.get("chart"),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # quiet
        pass

    def _send(self, code: int, body: dict) -> None:
        data = json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"ok": True})
        else:
            self._send(404, {"ok": False})

    def do_POST(self):
        if self.path != "/exec":
            self._send(404, {"ok": False})
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(length))
            result = run_code(
                req["code"], req["df_path"], float(req.get("timeout_s", 15.0))
            )
            self._send(200, result)
        except Exception as e:
            self._send(500, {"ok": False, "error": str(e)})


if __name__ == "__main__":
    os.makedirs("/work", exist_ok=True)
    server = HTTPServer(("0.0.0.0", 8800), Handler)
    server.serve_forever()
