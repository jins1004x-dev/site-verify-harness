# Copyright 2026 The site-verify-harness authors. Apache-2.0.
"""Local test doubles for the PLE evaluator, the model endpoint and an MCP app.

No Docker is needed: a real harness subprocess (serve.py) is started with PORT
and an OpenAI-compatible mock model, and this module plays the evaluator over
the WebSocket protocol (exec / read_file / write_file / http / log / usage).
"""

from __future__ import annotations

import base64
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import websockets.sync.client as ws_client

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
  with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    return s.getsockname()[1]


# ---------------------------------------------------------------------------
# Mock OpenAI-compatible endpoint
# ---------------------------------------------------------------------------
class ModelServer:
  """Serves POST /v1/chat/completions from a callable `respond(body) -> dict`."""

  def __init__(self, respond):
    self.respond = respond
    self.requests: list[dict] = []
    port = free_port()
    outer = self

    class Handler(BaseHTTPRequestHandler):
      def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        outer.requests.append(body)
        try:
          payload = outer.respond(body)
        except Exception as exc:  # noqa: BLE001
          payload = error_response(f"mock model failure: {exc}")
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

      def log_message(self, *args):  # silence
        pass

    self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    self.port = port
    self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    self.thread.start()

  @property
  def base_url(self) -> str:
    return f"http://127.0.0.1:{self.port}/v1"

  def close(self):
    self.httpd.shutdown()
    self.httpd.server_close()


def _usage(n: int) -> dict:
  return {
      "prompt_tokens": 1000 + n,
      "completion_tokens": 50 + n,
      "total_tokens": 1050 + 2 * n,
      "prompt_tokens_details": {"cached_tokens": 0},
  }


def text_response(text: str, n: int = 0) -> dict:
  return {
      "id": f"chatcmpl-{n}",
      "object": "chat.completion",
      "created": int(time.time()),
      "model": "mock-model",
      "choices": [{
          "index": 0,
          "message": {"role": "assistant", "content": text},
          "finish_reason": "stop",
      }],
      "usage": _usage(n),
  }


def tool_response(calls: list[tuple[str, dict]], n: int = 0) -> dict:
  """calls: [(name, arguments_dict), ...]"""
  return {
      "id": f"chatcmpl-{n}",
      "object": "chat.completion",
      "created": int(time.time()),
      "model": "mock-model",
      "choices": [{
          "index": 0,
          "message": {
              "role": "assistant",
              "content": None,
              "tool_calls": [{
                  "id": f"call_{n}_{i}",
                  "type": "function",
                  "function": {"name": name, "arguments": json.dumps(args)},
              } for i, (name, args) in enumerate(calls)],
          },
          "finish_reason": "tool_calls",
      }],
      "usage": _usage(n),
  }


def error_response(message: str) -> dict:
  return {"error": {"message": message, "type": "server_error"}}


# ---------------------------------------------------------------------------
# Mock MCP app (Streamable HTTP, JSON replies)
# ---------------------------------------------------------------------------
class MockMCP:
  def __init__(self, tools: list[dict]):
    self.tools = tools
    self.calls: list[tuple[str, dict]] = []
    port = free_port()
    outer = self

    class Handler(BaseHTTPRequestHandler):
      def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        msg = json.loads(self.rfile.read(length) or b"{}")
        method = msg.get("method")
        mid = msg.get("id")
        if method == "initialize":
          res = {
              "jsonrpc": "2.0",
              "id": mid,
              "result": {
                  "protocolVersion": "2025-06-18",
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "mock-apps", "version": "0.1"},
              },
          }
          status = 200
        elif method == "notifications/initialized":
          res, status = {}, 202
        elif method == "tools/list":
          res = {"jsonrpc": "2.0", "id": mid, "result": {"tools": outer.tools}}
          status = 200
        elif method == "tools/call":
          params = msg.get("params") or {}
          outer.calls.append((params.get("name"), params.get("arguments") or {}))
          res = {
              "jsonrpc": "2.0",
              "id": mid,
              "result": {
                  "content": [{"type": "text", "text": f"done: {params.get('name')} {json.dumps(params.get('arguments') or {})}"}],
                  "isError": False,
              },
          }
          status = 200
        else:
          res = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no such method"}}
          status = 200
        data = json.dumps(res).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Mcp-Session-Id", "mock-session-1")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

      def log_message(self, *args):
        pass

    self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    self.port = port
    self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
    self.thread.start()

  @property
  def url(self) -> str:
    return f"http://127.0.0.1:{self.port}/mcp/"

  def close(self):
    self.httpd.shutdown()
    self.httpd.server_close()


# ---------------------------------------------------------------------------
# Harness subprocess + evaluator loop
# ---------------------------------------------------------------------------
class HarnessRun:
  """Starts serve.py and plays the evaluator for one task."""

  def __init__(self, model_url: str, env_extra: dict | None = None):
    self.port = free_port()
    env = dict(os.environ)
    env.update({
        "PORT": str(self.port),
        "MODEL_NAME": "mock-model",
        "MODEL_API": "google-cloud/mock-model",
        "OPENAI_BASE_URL": model_url,
        "OPENAI_API_KEY": "test-key-not-a-secret",
        "REASONING_EFFORT": "high",
        "PYTHONUNBUFFERED": "1",
    })
    env.update(env_extra or {})
    self.proc = subprocess.Popen(
        [sys.executable, str(ROOT / "serve.py")],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

  def wait_listening(self, timeout: float = 20.0):
    end = time.time() + timeout
    while time.time() < end:
      try:
        with socket.create_connection(("127.0.0.1", self.port), timeout=0.5):
          return
      except OSError:
        if self.proc.poll() is not None:
          raise RuntimeError("harness exited early:\n" + self.proc.stdout.read())
        time.sleep(0.2)
    raise RuntimeError("harness did not listen on PORT")


def evaluate(harness: HarnessRun, *, instruction: str, workdir: Path,
             mcp_servers: list[dict] | None = None, timeout_sec: int = 120,
             budget_sec: int = 600) -> dict:
  """Connects as the evaluator, runs one task, returns collected messages."""
  harness.wait_listening()
  log: list[str] = []
  usage: list[dict] = []
  final_message = None
  errors: list[str] = []
  with ws_client.connect(f"ws://127.0.0.1:{harness.port}", max_size=16 * 2**20, open_timeout=10, close_timeout=5) as ws:
    ws.send(json.dumps({
        "type": "task",
        "protocol": 1,
        "session": "test-session",
        "instruction": instruction,
        "workdir": str(workdir),
        "limits": {
            "agent_timeout_sec": budget_sec,
            "exec_timeout_sec": timeout_sec,
            "max_output_bytes": 100000,
            "max_write_bytes": 10000000,
        },
        "mcp_servers": mcp_servers or [],
    }))
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
      try:
        raw = ws.recv(timeout=max(0.1, deadline - time.time()))
      except TimeoutError:
        break
      msg = json.loads(raw)
      kind = msg.get("type")
      if kind in ("log",):
        log.append(msg.get("text", ""))
      elif kind == "usage":
        usage.append(msg)
      elif kind == "done":
        final_message = msg.get("final_message")
        break
      elif kind == "error":
        errors.append(msg.get("message", ""))
        break
      elif kind == "exec":
        reply = _do_exec(msg, workdir)
        ws.send(json.dumps(reply))
      elif kind == "read_file":
        reply = _do_read(msg, workdir)
        ws.send(json.dumps(reply))
      elif kind == "write_file":
        reply = _do_write(msg, workdir)
        ws.send(json.dumps(reply))
      elif kind == "http":
        reply = _do_http(msg)
        ws.send(json.dumps(reply))
      else:
        pass
  return {
      "log": log,
      "usage": usage,
      "final_message": final_message,
      "errors": errors,
  }


def _resolve(path: str, workdir: Path) -> Path:
  p = Path(path)
  return p if p.is_absolute() else workdir / p


def _do_exec(msg: dict, workdir: Path) -> dict:
  command = msg["command"]
  timeout = int(msg.get("timeout_sec") or 120)
  try:
    proc = subprocess.run(
        ["bash", "-c", command], cwd=str(workdir), capture_output=True,
        timeout=timeout,
    )
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    return {"type": "result", "id": msg["id"], "ok": True, "exit_code": proc.returncode,
            "output": out[:100000], "truncated": len(out) > 100000, "timed_out": False}
  except subprocess.TimeoutExpired:
    return {"type": "result", "id": msg["id"], "ok": True, "exit_code": 124,
            "output": "", "truncated": False, "timed_out": True}


def _do_read(msg: dict, workdir: Path) -> dict:
  p = _resolve(msg["path"], workdir)
  try:
    data = p.read_bytes()
    return {"type": "result", "id": msg["id"], "ok": True,
            "content_b64": base64.b64encode(data).decode(), "size": len(data), "truncated": False}
  except OSError as exc:
    return {"type": "result", "id": msg["id"], "ok": False, "error": str(exc)}


def _do_write(msg: dict, workdir: Path) -> dict:
  p = _resolve(msg["path"], workdir)
  try:
    p.parent.mkdir(parents=True, exist_ok=True)
    data = base64.b64decode(msg.get("content_b64") or "")
    with open(p, "ab" if msg.get("append") else "wb") as fh:
      fh.write(data)
    return {"type": "result", "id": msg["id"], "ok": True, "size": p.stat().st_size}
  except OSError as exc:
    return {"type": "result", "id": msg["id"], "ok": False, "error": str(exc)}


def _do_http(msg: dict) -> dict:
  url = msg["url"]
  method = msg.get("method") or "POST"
  headers = msg.get("headers") or {}
  body = base64.b64decode(msg.get("body_b64") or "")
  req = urllib.request.Request(url, data=body if method != "GET" else None, headers=headers, method=method)
  try:
    with urllib.request.urlopen(req, timeout=30) as r:
      data = r.read()
      hdrs = {k: v for k, v in r.headers.items()}
      status = r.status
  except urllib.error.HTTPError as e:
    data = e.read()
    hdrs = {k: v for k, v in e.headers.items()}
    status = e.code
  return {"type": "result", "id": msg["id"], "ok": True, "status": status,
          "headers": hdrs, "body_b64": base64.b64encode(data).decode(), "truncated": False}
