# Copyright 2026 The site-verify-harness authors. Apache-2.0.
"""Unit tests for the pure helpers in harness.py (no server, no model)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import harness  # noqa: E402


def test_parse_json_object_fenced_and_noisy():
  text = "Here is the contract:\n```json\n{\"deliverables\": [{\"path\": \"/a/b.docx\"}]}\n```\nDone."
  assert harness.parse_json_object(text) == {"deliverables": [{"path": "/a/b.docx"}]}
  assert harness.parse_json_object("{\"verdict\": \"pass\", \"gaps\": []}")["verdict"] == "pass"
  assert harness.parse_json_object("no json here") is None
  assert harness.parse_json_object("") is None
  # braces inside strings must not break the scan
  noisy = "prefix {\"gap\": \"use {x} and } here\", \"verdict\": \"revise\"} suffix"
  assert harness.parse_json_object(noisy)["verdict"] == "revise"


def test_effort_for_families():
  assert harness.effort_for("claude-opus-5-5") == "max"
  assert harness.effort_for("glm-5.2") == "max"
  assert harness.effort_for("gemini-4-neon") == "xhigh"
  assert harness.effort_for("gemini-helium") == "xhigh"
  assert harness.effort_for("gemini-4-argon") == "high"
  assert harness.effort_for("gpt-oss-120b") == "high"


def test_budget_counts_and_caps(monkeypatch):
  monkeypatch.setattr(harness, "MODEL", "gemini-helium")
  b = harness.Budget(cap=10_000)
  b.add(5000, 1000, cached=2000)
  assert b.total == 6000
  assert b.calls == 1
  assert b.has_room(reserve=1500)  # 6000 < 10000 - 1500
  b.add(3000, 500, cached=0)
  assert not b.has_room(reserve=1500)  # 9500 >= 8500
  # gemini-helium pricing: $1.50 in / $7.50 out / $0.075 cached per 1M
  cost = harness.Budget()
  cost.add(1_000_000, 0, cached=1_000_000)
  assert abs(cost.cost_usd - 0.075) < 1e-9


def test_compact_shortens_then_drops_without_orphan_tools():
  msgs = [
      {"role": "system", "content": "s" * 400},
      {"role": "user", "content": "task"},
  ]
  for i in range(30):
    msgs.append({"role": "assistant", "content": None, "tool_calls": [
        {"id": f"c{i}", "type": "function", "function": {"name": "bash", "arguments": "{}"}}]})
    msgs.append({"role": "tool", "tool_call_id": f"c{i}", "content": "x" * 20000})
  before = harness.est_tokens(msgs)
  assert before > 130000
  changed = harness.compact(msgs, limit_tokens=30000)
  assert changed
  assert harness.est_tokens(msgs) <= 30000
  # integrity: every tool message follows its assistant tool-call message and
  # no assistant tool call is left without its result
  for idx, m in enumerate(msgs):
    if m["role"] == "tool":
      assert msgs[idx - 1]["role"] in ("assistant", "tool")
  pending = 0
  for m in msgs:
    if m["role"] == "assistant" and m.get("tool_calls"):
      pending = len(m["tool_calls"])
    elif m["role"] == "tool":
      pending -= 1
      assert pending >= 0
  assert msgs[0]["role"] == "system" and msgs[1]["role"] == "user"


def test_guess_and_contract_paths():
  instruction = "Save the memo to /app/output/memo.docx and the table to /app/output/quantities.csv. Ignore v1.2.3."
  assert harness.guess_deliverables(instruction) == ["/app/output/memo.docx", "/app/output/quantities.csv"]
  contract = {"deliverables": [{"path": "/x/model.ifc", "format": "ifc"}, {"path": "/x/notes.md"}]}
  assert harness.contract_paths(contract, instruction) == ["/x/model.ifc", "/x/notes.md"]
  assert harness.contract_paths({}, instruction) == ["/app/output/memo.docx", "/app/output/quantities.csv"]


def test_sh_quote_roundtrip():
  import subprocess
  payload = '["/a b/o\'k.json"]'
  out = subprocess.run(["bash", "-c", f"printf %s {harness._sh_quote(payload)}"], capture_output=True, text=True).stdout
  assert out == payload


def test_clip_keeps_head_and_tail():
  long = "a" * 100 + "MIDDLE" + "b" * 100
  out = harness.clip(long, 60)
  assert out.startswith("a") and out.endswith("b") and "characters cut" in out


def test_gate_script_contract_coverage(tmp_path):
  import json
  import subprocess
  memo = tmp_path / "memo.md"
  memo.write_text("The concrete mix design is 4000 psi at 28 days per ACI 318-19.")
  spec = [{"path": str(memo), "terms": ["concrete mix design", "vapor barrier"]}]
  cmd = "set -u\n" + harness.GATE_TEMPLATE.replace("$1", harness._sh_quote(json.dumps(spec)))
  out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout
  assert out.startswith("OK\t"), out
  assert "contract coverage 1/2" in out and "vapor barrier" in out

  # nothing from the contract appears -> the gate flags COVERAGE (a problem line)
  spec = [{"path": str(memo), "terms": ["vapor barrier"]}]
  cmd = "set -u\n" + harness.GATE_TEMPLATE.replace("$1", harness._sh_quote(json.dumps(spec)))
  out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout
  assert out.startswith("COVERAGE\t"), out

  # a missing deliverable is flagged MISSING
  spec = [{"path": str(tmp_path / "nope.docx"), "terms": []}]
  cmd = "set -u\n" + harness.GATE_TEMPLATE.replace("$1", harness._sh_quote(json.dumps(spec)))
  out = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True).stdout
  assert out.startswith("MISSING\t"), out


def _gate(payload: dict, cwd) -> str:
  import json
  import subprocess
  cmd = "set -u\n" + harness.GATE_TEMPLATE.replace("$1", harness._sh_quote(json.dumps(payload)))
  return subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, cwd=str(cwd)).stdout


def _mini_docx(path, text: str) -> None:
  import zipfile
  with zipfile.ZipFile(path, "w") as z:
    z.writestr("word/document.xml", f"<w:document><w:body><w:t>{text}</w:t></w:body></w:document>")


def test_gate_zip_members_coverage_and_named_files(tmp_path):
  """The 12 checks tasks submit output/submission.zip holding named members."""
  import zipfile
  work = tmp_path / "work"
  (work / "output").mkdir(parents=True)
  docx = tmp_path / "memo.docx"
  _mini_docx(docx, "concrete mix design 4000 psi per ACI 318-19")
  with zipfile.ZipFile(work / "output" / "submission.zip", "w") as z:
    z.write(docx, "memo.docx")
    z.writestr("data.csv", "a,b\n1,2\n")

  # relative path resolves from the workspace; coverage reads inside the archive
  payload = {
      "items": [{"path": "output/submission.zip", "terms": ["concrete mix design"]}],
      "required_names": ["memo.docx", "data.csv"],
      "workdir": str(work),
  }
  out = _gate(payload, work)
  assert out.startswith("OK\t"), out
  assert "zip ok, 2 members" in out and "contract coverage 1/1" in out
  assert "NAMED_MISSING" not in out, out

  # a named member that never made it into the zip is flagged
  payload["required_names"] = ["memo.docx", "missing.xlsx"]
  out = _gate(payload, work)
  assert "NAMED_MISSING\tmissing.xlsx" in out, out

  # a corrupt archive is UNPARSEABLE, not silently passed
  (work / "output" / "bad.zip").write_bytes(b"not a zip")
  out = _gate({"items": [{"path": "output/bad.zip", "terms": []}], "required_names": [],
               "workdir": str(work)}, work)
  assert out.startswith("UNPARSEABLE\t"), out

  # directory deliverables report a capped summary
  out = _gate({"items": [{"path": "output/", "terms": []}], "required_names": [],
               "workdir": str(work)}, work)
  assert out.startswith("DIR\t")
  assert "2 files" in out and "ext:" in out


def test_extract_required_names():
  instr = (
      "Write `output/submission.zip` containing exactly `deck_schedule.xlsx`, `deck_plan.dxf`; "
      "read `task.md` first. Return your work as a single Word document named Example_Memo.docx. "
      "Save it as Sample_Memo.docx."
  )
  names = harness.extract_required_names(instr)
  # paths (`output/submission.zip`) are deliverable paths, not named members: skipped
  assert names == ["deck_schedule.xlsx", "deck_plan.dxf",
                   "Example_Memo.docx", "Sample_Memo.docx"]
  assert harness.extract_required_names("no file names here") == []


def test_phase_shares_and_domain_hint():
  base, mcp = harness.phase_shares(False), harness.phase_shares(True)
  for shares in (base, mcp):
    seq = [shares["plan"], shares["work"], shares["critic1"], shares["fix1"],
           shares["critic2"], shares["fix2"]]
    assert seq == sorted(seq) and 0 < seq[0] and seq[-1] < 1
  assert mcp["work"] > base["work"]  # app-tool tasks get a longer work phase

  hint = harness.domain_hint("Design the roof deck diaphragm shear and the shear wall loads for ASCE 7 wind.")
  assert hint.startswith("DOMAIN HINT (structural)"), hint
  assert harness.domain_hint("") == ""
  assert harness.domain_hint("Say hello and list the files.") == ""
  # mixed signal (busway/PDU beside sprinklers/pipes) must abstain, not guess
  mixed = "Route the busway, the PDU cables and the sprinkler pipes through the MEP plenum."
  assert harness.domain_hint(mixed) == ""


def test_adapt_400_retries_without_unsupported_provider_params(monkeypatch):
  """Personal dev-run models (openai/<id>, gemini/<id>) may reject these params with 400."""
  class Err400(Exception):
    status_code = 400

  class Err500(Exception):
    status_code = 500

  monkeypatch.setattr(harness, "_REASONING_PARAM_OK", True)
  monkeypatch.setattr(harness, "_MAX_TOKENS_KEY", "max_completion_tokens")
  assert harness.adapt_400(Err400("Unsupported parameter: 'reasoning_effort' is not supported with this model.")) == "reasoning_effort"
  assert harness._REASONING_PARAM_OK is False
  assert harness.adapt_400(Err400("reasoning_effort: unknown field")) == ""
  assert harness.adapt_400(Err400('Unknown name "max_completion_tokens"')) == "max_completion_tokens"
  assert harness._MAX_TOKENS_KEY == "max_tokens"
  # unrelated 400s and other statuses stay on the normal recover path
  assert harness.adapt_400(Err400("context length exceeded")) == ""
  assert harness.adapt_400(Err500("reasoning_effort")) == ""
