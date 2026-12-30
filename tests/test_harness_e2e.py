# Copyright 2026 The site-verify-harness authors. Apache-2.0.
"""End-to-end tests of the harness over the real WebSocket protocol.

No Docker and no real model: tests/mock_env.py plays the evaluator and an
OpenAI-compatible model that follows a scripted trajectory.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import mock_env  # noqa: E402


class Script:
  """A scripted model: planner -> work -> critic(revise) -> fix -> critic(pass) -> final."""

  def __init__(self, report_path: str):
    self.report_path = report_path
    self.n = 0
    self.plan_calls = 0
    self.critic_calls = 0
    self.work_calls = 0
    self.final_calls = 0
    self.seen_systems: list[str] = []

  def __call__(self, body: dict) -> dict:
    msgs = body["messages"]
    sys_text = msgs[0]["content"] if isinstance(msgs[0].get("content"), str) else ""
    self.seen_systems.append(sys_text[:60])
    self.n += 1
    n = self.n
    if sys_text.startswith("You are a principal engineer scoping"):
      self.plan_calls += 1
      if self.plan_calls == 1:
        return mock_env.tool_response([("bash", {"command": "ls -la"})], n)
      contract = {
          "deliverables": [{
              "path": self.report_path,
              "format": "json",
              "must_include": ["value in kN"],
              "checks": ["json.load"],
          }],
          "given": ["a load"],
          "codes": ["ASCE 7-22"],
          "risks": ["units"],
          "steps": ["compute", "write"],
      }
      return mock_env.text_response(json.dumps(contract), n)
    if sys_text.startswith("You are a licensed engineer"):
      self.work_calls += 1
      last_user = max(i for i, m in enumerate(msgs) if m["role"] == "user")
      tail = msgs[last_user:]
      tools = [m for m in tail if m["role"] == "tool"]
      fix_round = "INDEPENDENT REVIEW ROUND" in str(tail[0].get("content", ""))
      if not fix_round:
        if len(tools) == 0:
          return mock_env.tool_response(
              [("bash", {"command": "python3 -c 'print(6*7)'"})], n)
        if len(tools) == 1:
          return mock_env.tool_response(
              [("write_file", {"path": self.report_path,
                               "content": json.dumps({"value": 42})})], n)
        return mock_env.text_response("Wrote report.json with value 42.", n)
      if len(tools) == 0:
        return mock_env.tool_response(
            [("write_file", {"path": self.report_path,
                             "content": json.dumps({"value": 43, "unit": "kN"})})], n)
      return mock_env.text_response("Revised report.json: value 43 kN.", n)
    if sys_text.startswith("You are an independent senior reviewer"):
      self.critic_calls += 1
      if self.critic_calls == 1:
        return mock_env.text_response(json.dumps({
            "verdict": "revise",
            "gaps": [{"deliverable": self.report_path, "severity": "high",
                      "gap": "value must be 43 kN, not 42"}],
        }), n)
      return mock_env.text_response(json.dumps({"verdict": "pass", "gaps": []}), n)
    if sys_text.startswith("You write the closing summary"):
      self.final_calls += 1
      return mock_env.text_response(
          f"Closing summary: {self.report_path} holds value 43 kN per ASCE 7-22.", n)
    return mock_env.text_response("unexpected phase", n)


def test_plan_work_gate_critic_fix_final(tmp_path):
  workdir = tmp_path / "app"
  workdir.mkdir()
  report = str(workdir / "out" / "report.json")
  script = Script(report)
  model = mock_env.ModelServer(script)
  harness = mock_env.HarnessRun(model.base_url, {"MAX_FIX_ROUNDS": "2",
                                                 "CONTEXT_TOKEN_LIMIT": "130000"})
  try:
    result = mock_env.evaluate(
        harness,
        instruction=f"Compute the wind load and write {report} as JSON with the value in kN.",
        workdir=workdir,
        budget_sec=300,
        timeout_sec=90,
    )
  finally:
    harness.proc.terminate()
    try:
      harness.proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
      harness.proc.kill()
    model.close()

  assert not result["errors"], result["errors"]
  assert result["final_message"], "the harness must send done with a final_message"
  assert "Closing summary" in result["final_message"]
  assert report in result["final_message"]

  # The fix the critic asked for landed in the deliverable.
  written = json.loads(Path(report).read_text())
  assert written == {"value": 43, "unit": "kN"}

  logs = "\n".join(result["log"])
  for marker in ("phase: recon", "phase: plan", "phase: work", "phase: critic1",
                 "phase: fix1", "phase: critic2", "phase: final"):
    assert marker in logs, f"missing phase log {marker}\n{logs}"
  # phases ran in this order
  order = [logs.index(m) for m in ("phase: plan", "phase: work", "phase: critic1",
                                   "phase: fix1", "phase: critic2", "phase: final")]
  assert order == sorted(order)
  assert "GATE: all deliverables present and parse." in logs
  # The gate flagged the pre-fix state, the critic found the gap and the fix ran.
  assert "critic1: verdict=revise gaps=1" in logs
  assert "critic2: verdict=pass gaps=0" in logs
  assert "contract deliverables:" in logs

  # Usage was reported for every model call, and the phases ran in order.
  assert len(result["usage"]) == len(model.requests) >= 6
  assert all(u["model"] == "mock-model" for u in result["usage"])
  assert sum(u["input_tokens"] for u in result["usage"]) > 0
  # The planner never received write tools; the worker did.
  plan_reqs = [r for r in model.requests if r["messages"][0]["content"].startswith("You are a principal")]
  assert plan_reqs and all(
      {t["function"]["name"] for t in r.get("tools", [])} == {"bash", "read_file"}
      for r in plan_reqs
  )
  # Mid-run info: the harness logged a token/cost line.
  assert "cost~$" in logs


class MCPScript:
  """Planner answers directly; the worker discovers and calls an MCP app tool."""

  def __init__(self, report_path: str):
    self.report_path = report_path
    self.n = 0
    self.critic_calls = 0
    self.search_seen = False
    self.call_seen = False

  def __call__(self, body: dict) -> dict:
    msgs = body["messages"]
    sys_text = msgs[0]["content"] if isinstance(msgs[0].get("content"), str) else ""
    self.n += 1
    n = self.n
    if sys_text.startswith("You are a principal engineer scoping"):
      assert "APP TOOLS" in sys_text or "mcp_search" in sys_text
      return mock_env.text_response(json.dumps({
          "deliverables": [{"path": self.report_path, "format": "json"}],
          "given": [], "codes": [], "risks": [], "steps": [],
      }), n)
    if sys_text.startswith("You are a licensed engineer"):
      names = {t["function"]["name"] for t in body.get("tools", [])}
      assert {"mcp_search", "mcp_call"} <= names, names
      last_user = max(i for i, m in enumerate(msgs) if m["role"] == "user")
      tools = [m for m in msgs[last_user:] if m["role"] == "tool"]
      if not tools:
        return mock_env.tool_response([("mcp_search", {"query": "document memo review"})], n)
      if len(tools) == 1:
        assert "apps::create_memo" in tools[0]["content"], tools[0]["content"]
        self.search_seen = True
        return mock_env.tool_response([("mcp_call", {
            "tool": "apps::create_memo",
            "arguments": json.dumps({"title": "Memo", "body": "hello"}),
        })], n)
      if len(tools) == 2:
        assert "done: create_memo" in tools[1]["content"], tools[1]["content"]
        self.call_seen = True
        return mock_env.tool_response(
            [("write_file", {"path": self.report_path,
                             "content": json.dumps({"memo_created": True})})], n)
      return mock_env.text_response("Memo created in the app and recorded.", n)
    if sys_text.startswith("You are an independent senior reviewer"):
      self.critic_calls += 1
      return mock_env.text_response(json.dumps({"verdict": "pass", "gaps": []}), n)
    return mock_env.text_response(
        f"Closing summary: memo created via app; record at {self.report_path}.", n)


def test_mcp_tools_are_offloaded_and_usable(tmp_path):
  workdir = tmp_path / "app"
  workdir.mkdir()
  report = str(workdir / "out" / "memo.json")
  mcp = mock_env.MockMCP([
      {"name": "read_email", "description": "Read an email message by id from the mailbox.",
       "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
      {"name": "create_memo", "description": "Create a document memo in the document review application.",
       "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}, "body": {"type": "string"}},
                       "required": ["title", "body"]}},
      {"name": "list_sheets", "description": "List spreadsheets in the workbook app.",
       "inputSchema": {"type": "object", "properties": {}}},
  ])
  script = MCPScript(report)
  model = mock_env.ModelServer(script)
  harness = mock_env.HarnessRun(model.base_url)
  try:
    result = mock_env.evaluate(
        harness,
        instruction="Create a review memo using the document app and record the result.",
        workdir=workdir,
        mcp_servers=[{"name": "apps", "url": mcp.url, "transport": "streamable-http"}],
        budget_sec=300,
        timeout_sec=90,
    )
  finally:
    harness.proc.terminate()
    try:
      harness.proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
      harness.proc.kill()
    model.close()
    mcp.close()

  assert not result["errors"], result["errors"]
  logs = "\n".join(result["log"])
  assert script.search_seen and script.call_seen
  assert mcp.calls and mcp.calls[0][0] == "create_memo"
  assert mcp.calls[0][1] == {"title": "Memo", "body": "hello"}
  assert "apps: 3 tools" in logs
  assert "critic1: verdict=pass" in logs
  assert json.loads(Path(report).read_text()) == {"memo_created": True}
  # The big catalog never enters the context: no tool description text is in a request.
  for req in model.requests:
    blob = json.dumps(req["messages"])
    assert "Read an email message by id" not in blob or "3 app tools" in blob
  # No MCP tool schema is sent as a function definition; only the two bridge tools are.
  for req in model.requests:
    for t in req.get("tools", []):
      assert t["function"]["name"] not in ("create_memo", "read_email", "list_sheets")
