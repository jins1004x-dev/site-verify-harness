# Copyright 2026 The site-verify-harness authors.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""site-verify-harness: a domain-verification harness for PLE.

Per task the harness runs five phases inside one WebSocket session:

1. RECON   - a deterministic shell sweep of the task folder (no model call).
2. PLAN    - a read-only planner turns the instruction and the task files into
             a machine-readable deliverable contract (paths, formats, asks).
3. WORK    - the engineer acts on the contract with bash / read_file /
             write_file and, when the task serves them, MCP app tools.
4. GATE    - a deterministic, token-free check that every deliverable exists,
             is a regular non-empty file, and parses in its declared format.
5. CRITIC  - a fresh-context reviewer re-opens the deliverables, recomputes
             the key numbers independently and returns a JSON gap list; the
             engineer fixes the gaps. Up to MAX_FIX_ROUNDS rounds.

A FINAL call (no tools) writes the closing summary that rubric graders read.

Two budgets are enforced: wall-clock time (share deadlines per phase, always
finishing before `agent_timeout_sec`) and tokens (a soft cap below the 100M
per-task Stage 2 cap, counted as input + output including cache reads).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import traceback
from dataclasses import dataclass, field

import openai

import taskbridge

# ---------------------------------------------------------------------------
# Model configuration
# ---------------------------------------------------------------------------
MODEL = os.environ.get("MODEL_NAME", "unknown-model")

# Reasoning effort: the highest level each family accepts on the evaluation
# gateway (docs/models.md + the Dec-30 organiser clarification). REASONING_EFFORT
# overrides it (e.g. "medium" for cheap ablation runs).
_MAX_EFFORT = ("claude", "glm")
_XHIGH_EFFORT = ("gemini-4-neon", "gemini-4-hydrogen", "gemini-helium")


def effort_for(model: str) -> str:
  m = (model or "").lower()
  if any(k in m for k in _MAX_EFFORT):
    return "max"
  if any(k in m for k in _XHIGH_EFFORT):
    return "xhigh"
  return "high"


EFFORT = os.environ.get("REASONING_EFFORT") or effort_for(MODEL)
MAX_OUTPUT_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))

# A dev run on a personal model (openai/<id>, gemini/<id> through the provider's
# OpenAI-compatible endpoint) may reject reasoning_effort or max_completion_tokens
# with HTTP 400. Drop the parameter the provider names once and retry instead of
# losing the whole task to one 400. The sponsored gateway accepts both.
_REASONING_PARAM_OK = True
_MAX_TOKENS_KEY = "max_completion_tokens"


def adapt_400(exc: Exception) -> str:
  """Returns the parameter to drop when a 400 names reasoning_effort or max_completion_tokens."""
  global _REASONING_PARAM_OK, _MAX_TOKENS_KEY
  if getattr(exc, "status_code", None) != 400:
    return ""
  low = str(exc).lower()
  if "reasoning_effort" in low and _REASONING_PARAM_OK:
    _REASONING_PARAM_OK = False
    return "reasoning_effort"
  if "max_completion_tokens" in low and _MAX_TOKENS_KEY == "max_completion_tokens":
    _MAX_TOKENS_KEY = "max_tokens"
    return "max_completion_tokens"
  return ""

# Locked Stage-2 price table (USD per 1M tokens: input, output, cached input).
PRICES = {
    "gemini-4-carbon": (4.00, 20.00, 0.20),
    "gemini-4-neon": (3.00, 15.00, 0.15),
    "gemini-4-hydrogen": (1.50, 7.50, 0.075),
    "gemini-4-argon": (4.00, 20.00, 0.20),
    "gemini-helium": (1.50, 7.50, 0.075),
    "gemini-3.8-flash": (1.50, 7.50, 0.15),
    "gemini-3.1-pro-preview": (2.00, 12.00, 0.20),
    "gemma-4-26b": (0.15, 0.60, 0.015),
    "claude-opus-5-6": (4.00, 20.00, 0.20),
    "claude-sonnet-5-6": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "gpt-oss-120b": (0.09, 0.36, 0.0),
    "glm-5.2": (1.40, 4.40, 0.14),
    "llama-4-maverick": (0.35, 1.15, 0.0),
}

# ---------------------------------------------------------------------------
# Budgets and limits
# ---------------------------------------------------------------------------
# Soft cap below the 100M-token Stage-2 per-task cap (input+output, cache reads
# included). A reserve is kept for the closing summary.
TOKEN_BUDGET = int(os.environ.get("TOKEN_BUDGET", str(85_000_000)))
TOKEN_RESERVE = int(os.environ.get("TOKEN_RESERVE", "1_500_000"))
# Conversation size above which older tool results are shortened.
CONTEXT_TOKEN_LIMIT = int(os.environ.get("CONTEXT_TOKEN_LIMIT", "130000"))
# A tool result longer than this loses its middle.
RESULT_CHARS = int(os.environ.get("RESULT_CHARS", "20000"))
# A tool result cut by compaction keeps this many characters.
CUT_KEEP = 1500
# Seconds kept free at the end for the FINAL summary call. 14 of the 29 dev tasks
# are graded partly on the closing summary (rubric), so the reserve is 120 s.
FINAL_RESERVE_SEC = 120
# Seconds between retries once the SDK's own quick retries are exhausted.
RETRY_WAITS = (5, 15, 30, 60, 120)
# How endpoints word a 400 saying the conversation no longer fits the context.
CONTEXT_FULL = re.compile(
    r"context.?(length|window)|prompt is too long|maximum prompt length"
    r"|exceed[^.]{0,40}(token|context)",
    re.I,
)
MAX_NUDGES = 2
MAX_FIX_ROUNDS = int(os.environ.get("MAX_FIX_ROUNDS", "2"))
DEFAULT_TOTAL_SEC = 6 * 3600

# Phase ends as a share of the task's time budget. Every dev task gets the same
# 360 min, but 12 of 29 tasks (all rubric) also drive 8-13 MCP app servers, so
# their work phase shares time with the app calls; the critic round starts later
# for them. The final fix round ends at 95% and the closing summary gets the rest.
PHASE_SHARES = {
    False: {"plan": 0.05, "work": 0.58, "critic1": 0.72, "fix1": 0.82,
            "critic2": 0.89, "fix2": 0.95},
    True: {"plan": 0.05, "work": 0.60, "critic1": 0.73, "fix1": 0.83,
           "critic2": 0.89, "fix2": 0.95},
}


def phase_shares(has_mcp: bool) -> dict:
  """Phase deadlines as shares of the task budget (MCP tasks get a longer work phase)."""
  return dict(PHASE_SHARES[bool(has_mcp)])

WRAP_UP = {
    "role": "user",
    "content": "Time for this step is up. Stop calling tools and reply with what you have.",
}

# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------
PLANNER_SYSTEM = """You are a principal engineer scoping a task for a colleague who will work in a \
Linux container with NO internet access. The shell starts in {workdir}. Use only your read-only tools \
(bash, read_file) to inspect the task's files; never create or change a file.

Read the whole instruction. Then reply with ONE JSON object and nothing else (no markdown fence):

{{"deliverables": [{{"path": "<exact absolute path the task asks for>", "format": "docx|xlsx|pptx|pdf|md|csv|json|yaml|py|ifc|zip|txt|...", "must_include": ["each asked item: number, table, section, drawing, memo point"], "checks": ["a concrete way to verify it"]}}],
 "given": ["the key given data with numbers and their units"],
 "codes": ["codes/standards or editions the task or its files cite"],
 "risks": ["domain traps: unit conversions, code editions, drawing callouts, sub-questions easy to miss, input-file quirks"],
 "steps": ["ordered plan, 5-15 steps"]}}

Rules: list EVERY deliverable the grader will read, at its exact path, including every sub-question or \
attachment the task asks for. If the task names a deliverable folder, list the folder and the files it must hold. \
If the task says a format may be chosen, pick one graders extract directly (docx, xlsx, md, csv, json, pdf). \
If the task asks for an archive (submission.zip), list the archive path and put the names of its required \
member files in must_include. If the task names a file (e.g. 'named X.docx' or 'Save it as X'), use that \
file name; a relative path under the working directory is fine."""

WORKER_SYSTEM = """You are a licensed engineer (structural, civil, electrical or mechanical) working on a \
task in a Linux container with no internet access. bash starts in {workdir}; your tools act inside the task \
container. A planner has left a deliverable contract, and an independent reviewer will later re-check your \
deliverables against the task. Work like an engineer issuing a stamped deliverable:

1. CHECKLIST FIRST. Keep the contract's list of deliverables and every asked item in view. Never drop a \
sub-question, table, signature block, or file the task asks for.
2. READ THE SOURCES BEFORE COMPUTING. Extract text/tables from the actual PDFs, spreadsheets, DXFs, IFCs or \
databases with Python (pdfplumber, pypdf, openpyxl, pandas, ezdxf, ifcopenshell...). Quote the governing note \
or table row you rely on. Drawing callouts and general notes override assumptions.
3. CITE THE RULE. Name the code, edition and clause you apply (e.g. ASCE 7-22 §27.3, ACI 318-19 §22.5, \
NEC 2023 220.82, ASHRAE 90.1-2022). If the task's files give a value, use theirs over any default.
4. COMPUTE WITH CODE, NOT IN YOUR HEAD. Write Python, print intermediates, and carry units dimensionally on \
every conversion (kN vs kip, Pa/psf/kPa, mm vs in, m3/h vs gpm, deg C vs F). State units on every number \
you report. Check orders of magnitude with an independent bound.
5. WRITE A COMPLETE DELIVERABLE EARLY. Create the first full version at the exact requested path and format \
before you polish anything; then refine it. Do not leave placeholder or TODO text. If the task asks for an \
archive (`output/submission.zip`), build it with exactly the named member files at the exact names the task \
gives and no extra members, then confirm with `zipfile.ZipFile(path).namelist()`.
6. RE-OPEN AND VERIFY. Read every deliverable back (parse docx/xlsx/json/csv), confirm it is complete, \
internally consistent (table vs text), and answers every asked item.
7. KEEP THE TREE CLEAN. Put only deliverables where the grader reads them; keep scratch work in /tmp. \
Do not delete or overwrite files the task says to keep.
8. FINISH WITH A SUMMARY. When done, reply without calling a tool: each deliverable with its exact path, the \
key quantitative results, and the assumptions you made."""

CRITIC_SYSTEM = """You are an independent senior reviewer of an engineer's work on a task in a Linux container \
with no internet access (bash starts in {workdir}). You get: the task instruction, the deliverable contract, \
the deterministic artifact-gate report, and the engineer's summary. Do NOT create or change any file.

Do this: open every deliverable (parse docx/xlsx/pdf/csv/json/py), check the path, the format and every item \
the task asks for, and RECOMPUTE the key numbers yourself with Python from the source files. Then look \
specifically for the failure modes agents usually have on engineering tasks: misreading a drawing callout or \
general note; applying the wrong code clause or edition; a unit error or a missing conversion; an answer \
missing for a sub-question; stopping early with a stub or placeholder; units omitted; sign or rounding errors; \
a table that contradicts the narrative; a deliverable saved in the wrong place or wrong format. For a rubric \
or checks-judge task the instruction lists many separate asks (often 10-48): enumerate every one of them and \
confirm each is answered in the deliverable or the closing summary. If a deliverable is an archive, open it and \
check that every named member exists and is not empty; if it is a directory, check the named files are inside it.

Reply with ONE JSON object and nothing else (no markdown fence):
{{"verdict": "pass" or "revise",
  "gaps": [{{"deliverable": "<path>", "severity": "high|medium|low", "gap": "<specific, actionable defect>"}}]}}

Use "pass" only when every required deliverable exists, is well formed, and no material error remains. List \
gaps from most to least important, at most 12, each specific enough to fix. Do not pad with praise."""

FINAL_SYSTEM = """You write the closing summary of an engineering task. Graders read it with the deliverables. \
Reply with plain text (no markdown headers), under 220 words: each deliverable with its exact path, the key \
quantitative results with units, the code or basis you applied, and any assumption or limitation. Use only \
facts from the material given; never invent a number."""

# ---------------------------------------------------------------------------
# Tool definitions
# ---------------------------------------------------------------------------


def _tool(name: str, description: str, required: dict, optional: dict | None = None):
  props = {k: {"type": v} for k, v in required.items()}
  for k, v in (optional or {}).items():
    props[k] = {"type": v}
  return {
      "type": "function",
      "function": {
          "name": name,
          "description": description,
          "parameters": {
              "type": "object",
              "properties": props,
              "required": list(required),
          },
      },
  }


BASE_TOOLS = [
    _tool(
        "bash",
        "Run a bash command inside the task container (starts in workdir; default 120 s limit) and return exit code and output.",
        {"command": "string"},
        {"timeout_sec": "integer"},
    ),
    _tool("read_file", "Read a text file from the task container.", {"path": "string"}),
    _tool(
        "write_file",
        "Create or overwrite a text file in the task container; parent folders are created.",
        {"path": "string", "content": "string"},
    ),
]
BASH_TOOL, READ_TOOL, WRITE_TOOL = BASE_TOOLS
# The planner and the critic may look but not touch: bash and read_file only.
READ_ONLY_TOOLS = [BASH_TOOL, READ_TOOL]

MCP_TOOLS = [
    _tool(
        "mcp_search",
        "Search the task's app tools (documents, spreadsheets, email, calendar, CAD) by keywords; returns matching tool names with their arguments.",
        {"query": "string"},
    ),
    _tool(
        "mcp_call",
        "Call an app tool found with mcp_search. `arguments` is a JSON object string matching the tool's arguments.",
        {"tool": "string"},
        {"arguments": "string"},
    ),
]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def clip(text: str, limit: int | None = None) -> str:
  limit = limit or RESULT_CHARS
  if len(text) <= limit:
    return text
  half = limit // 2
  return (
      f"{text[:half]}\n[... {len(text) - limit} characters cut ...]\n{text[-half:]}"
  )


def est_tokens(messages: list[dict]) -> int:
  """Cheap token estimate for a chat transcript (about 4 characters a token)."""
  total = 0
  for m in messages:
    c = m.get("content")
    if isinstance(c, str):
      total += len(c)
    elif isinstance(c, list):
      total += sum(len(str(x.get("text", ""))) for x in c if isinstance(x, dict))
    for call in m.get("tool_calls") or []:
      fn = call.get("function") or {}
      total += len(str(fn.get("arguments") or "")) + len(str(fn.get("name") or ""))
  return total // 4


def parse_json_object(text: str):
  """Extracts the first JSON object from a model reply, tolerating code fences."""
  if not text:
    return None
  t = text.strip()
  if t.startswith("```"):
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"```\s*$", "", t).strip()
  try:
    obj = json.loads(t)
    if isinstance(obj, dict):
      return obj
  except ValueError:
    pass
  start = t.find("{")
  while start != -1:
    depth, in_str, esc = 0, False, False
    for i in range(start, len(t)):
      ch = t[i]
      if in_str:
        if esc:
          esc = False
        elif ch == "\\":
          esc = True
        elif ch == '"':
          in_str = False
        continue
      if ch == '"':
        in_str = True
      elif ch == "{":
        depth += 1
      elif ch == "}":
        depth -= 1
        if depth == 0:
          try:
            obj = json.loads(t[start : i + 1])
            if isinstance(obj, dict):
              return obj
          except ValueError:
            break
    start = t.find("{", start + 1)
  return None


def marked(messages: list[dict]) -> list[dict]:
  """Marks the system prompt and newest message for Claude prompt caching."""
  if "claude" not in MODEL.lower():
    return messages
  out = list(messages)
  for i in (0, len(out) - 1):
    if 0 <= i < len(out):
      m = out[i]
      content = m.get("content")
      if isinstance(content, str) and content:
        out[i] = {
            **m,
            "content": [{
                "type": "text",
                "text": content,
                "cache_control": {"type": "ephemeral"},
            }],
        }
  return out


# ---------------------------------------------------------------------------
# Budget bookkeeping
# ---------------------------------------------------------------------------
@dataclass
class Budget:
  """Token and cost accounting for one task, as reported to the evaluator."""

  cap: int = TOKEN_BUDGET
  input_tokens: int = 0
  output_tokens: int = 0
  cached_tokens: int = 0
  calls: int = 0
  cost_usd: float = 0.0

  @property
  def total(self) -> int:
    return self.input_tokens + self.output_tokens

  def add(self, input_tokens: int, output_tokens: int, cached: int) -> None:
    self.calls += 1
    self.input_tokens += input_tokens
    self.output_tokens += output_tokens
    self.cached_tokens += cached
    price = PRICES.get(MODEL.lower())
    if price:
      p_in, p_out, p_cached = price
      uncached = max(0, input_tokens - cached)
      self.cost_usd += (
          uncached * p_in + cached * p_cached + output_tokens * p_out
      ) / 1_000_000

  def has_room(self, reserve: int = TOKEN_RESERVE) -> bool:
    return self.total < self.cap - reserve

  def line(self) -> str:
    return (
        f"calls={self.calls} in={self.input_tokens} out={self.output_tokens} "
        f"cached={self.cached_tokens} total={self.total} cost~${self.cost_usd:.2f}"
    )


# ---------------------------------------------------------------------------
# Context compaction
# ---------------------------------------------------------------------------
def _segments(messages: list[dict]) -> list[list[dict]]:
  """Groups the transcript into atomic units: one message, or an assistant
  tool-call message with all of its tool results."""
  segs: list[list[dict]] = []
  for m in messages:
    if m.get("role") == "tool" and segs and segs[-1][-1].get("role") == "tool":
      segs[-1].append(m)
    elif m.get("role") == "tool" and segs and (
        segs[-1][0].get("role") == "assistant" and segs[-1][0].get("tool_calls")
    ):
      segs[-1].append(m)
    else:
      segs.append([m])
  return segs


def compact(messages: list[dict], limit_tokens: int = CONTEXT_TOKEN_LIMIT) -> bool:
  """Shortens older tool results (and, if needed, drops older steps) in place.

  Returns True when the transcript was changed.
  """
  if est_tokens(messages) <= limit_tokens:
    return False
  changed = False
  # Pass 1: shorten old tool results, oldest first.
  for m in messages:
    if est_tokens(messages) <= limit_tokens:
      break
    if m.get("role") == "tool" and isinstance(m.get("content"), str) and len(
        m["content"]
    ) > CUT_KEEP:
      m["content"] = (
          m["content"][:CUT_KEEP]
          + "\n[... older tool output shortened to save context; run the tool again if you need it]"
      )
      changed = True
  if est_tokens(messages) <= limit_tokens:
    return changed
  # Pass 2: drop the oldest steps, pinning the opening system+user turns (the
  # task and the deliverable contract live there) and the newest step. An
  # assistant tool-call message is never split from its tool results.
  system = messages[0]
  body = messages[1:]
  segs = _segments(body)
  dropped = 0
  while len(segs) > 2 and est_tokens([system, *[m for s in segs for m in s]]) > limit_tokens:
    segs.pop(1)  # index 0 is the opening user turn: the task + contract, always kept
    dropped += 1
  if dropped:
    note = {
        "role": "user",
        "content": f"[{dropped} earlier steps were dropped from this transcript to save context. "
        "The deliverable contract above and the files on disk are the source of truth.]",
    }
    segs.insert(1, [note])
    messages[1:] = [m for s in segs for m in s]
    changed = True
  return changed


# ---------------------------------------------------------------------------
# MCP hub: offloads the app-tool catalog (can be ~500 KB) from the context
# ---------------------------------------------------------------------------
class MCPHub:
  """Holds the task's MCP clients and a searchable catalog of their tools."""

  def __init__(self, session):
    self.session = session
    self.clients: dict[str, taskbridge.MCPClient] = {}
    self.catalog: list[dict] = []
    self.notes: list[str] = []

  @property
  def ready(self) -> bool:
    return bool(self.catalog)

  async def start(self) -> "MCPHub":
    for i, server in enumerate(self.session.mcp_servers or []):
      if not isinstance(server, dict):
        continue
      name = str(server.get("name") or f"app{i}")
      url = server.get("url")
      if not url:
        continue
      try:
        client = taskbridge.MCPClient(
            self.session, url, client="site-verify-harness", timeout_sec=300
        )
        await client.initialize()
        tools = await client.list_tools()
        self.clients[name] = client
        for t in tools:
          self.catalog.append({
              "qname": f"{name}::{t['name']}",
              "server": name,
              "name": t["name"],
              "description": str(t.get("description") or ""),
              "schema": t.get("inputSchema") or {},
          })
        self.notes.append(f"{name}: {len(tools)} tools")
      except Exception as exc:  # a broken app must not sink the task
        self.notes.append(f"{name}: unavailable ({type(exc).__name__}: {str(exc)[:120]})")
    return self

  def search(self, query: str, k: int = 12) -> str:
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9_]{3,}", query or "")][:12]
    scored = []
    for t in self.catalog:
      hay = f"{t['name']} {t['description']}".lower()
      score = sum(hay.count(w) for w in set(words))
      if score:
        scored.append((score, len(t["name"]), t))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked = [t for _, _, t in scored[:k]] or self.catalog[:k]
    lines = []
    for t in picked:
      schema = t["schema"] if isinstance(t["schema"], dict) else {}
      props = schema.get("properties") or {}
      required = set(schema.get("required") or [])
      args = []
      for key, spec in list(props.items())[:25]:
        typ = spec.get("type", "any") if isinstance(spec, dict) else "any"
        if isinstance(typ, list):
          typ = "|".join(str(x) for x in typ)
        args.append(f"{key}{'*' if key in required else ''}: {typ}")
      desc = " ".join(t["description"].split())[:360]
      lines.append(f"- {t['qname']} — {desc} | args: {', '.join(args) or 'none'}")
    head = f"{len(self.catalog)} app tools; best {len(picked)} for '{query}':"
    return head + "\n" + "\n".join(lines)

  async def call(self, qname: str, arguments: dict) -> str:
    tool = next((t for t in self.catalog if t["qname"] == qname), None)
    if tool is None:
      return f"error: there is no app tool named {qname!r}; call mcp_search first"
    client = self.clients.get(tool["server"])
    if client is None:
      return f"error: app server {tool['server']!r} is unavailable"
    result = await client.call_tool(tool["name"], arguments)
    return format_mcp_result(result)


def format_mcp_result(result) -> str:
  if not isinstance(result, dict):
    return clip(str(result))
  parts = []
  content = result.get("content")
  if isinstance(content, list):
    for item in content:
      if isinstance(item, dict) and item.get("type") == "text":
        parts.append(str(item.get("text") or ""))
      elif isinstance(item, dict):
        parts.append(f"[{item.get('type', 'non-text')} content]")
  elif result.get("structuredContent") is not None:
    parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
  text = "\n".join(parts) or json.dumps(result, ensure_ascii=False)
  if result.get("isError"):
    text = "TOOL ERROR: " + text
  return clip(text)


# ---------------------------------------------------------------------------
# The session context
# ---------------------------------------------------------------------------
@dataclass
class Ctx:
  session: object
  budget: Budget = field(default_factory=Budget)
  start: float = field(default_factory=time.monotonic)
  total: float = DEFAULT_TOTAL_SEC
  hub: MCPHub | None = None
  contract: dict = field(default_factory=dict)
  gate: str = ""
  summary: str = ""
  failures: list = field(default_factory=list)

  def at(self, share: float) -> float:
    return self.start + self.total * share

  def left(self) -> float | None:
    return self.session.time_left()

  @property
  def tools(self) -> list[dict]:
    tools = list(BASE_TOOLS)
    if self.hub is not None and self.hub.ready:
      tools += MCP_TOOLS
    return tools

  def mcp_note(self) -> str:
    if self.hub is None or not self.hub.ready:
      return ""
    return (
        "\n\nAPP TOOLS. This task serves project applications over MCP ("
        + "; ".join(self.hub.notes)
        + "). Their full catalog is large, so it is not shown here: call mcp_search with keywords "
        "to find a tool and its arguments, then mcp_call with a JSON object string as `arguments`. "
        "Use the app tools when the task says the work lives in those apps (email, documents, "
        "spreadsheets, CAD); use bash for everything on disk. When the task names a document file "
        "(e.g. a memo .docx), create it with the matching app tool and also save a copy under "
        "`output/` in the workspace so either grader location finds it."
    )


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------
async def run_tool(ctx: Ctx, fn: dict) -> str:
  session = ctx.session
  name = fn.get("name")
  try:
    args = json.loads(fn.get("arguments") or "{}")
    if not isinstance(args, dict):
      raise TypeError("not a JSON object")
    fn["arguments"] = json.dumps(args, allow_nan=False)
  except (TypeError, ValueError) as exc:
    fn["arguments"] = "{}"
    return f"error: the arguments are not a JSON object ({exc}); send the call again"
  try:
    if name == "bash":
      command = args["command"]
      timeout = args.get("timeout_sec") or 120
      try:
        timeout = int(timeout)
      except (TypeError, ValueError):
        timeout = 120
      result = await session.exec(command, timeout_sec=max(1, min(timeout, 600)))
      out = result.get("output") or ""
      tail = ""
      if result.get("timed_out"):
        tail = "\n[command timed out]"
      elif result.get("truncated"):
        tail = "\n[output truncated by the evaluator]"
      return clip(f"exit code {result['exit_code']}\n{out}{tail}")
    if name == "read_file":
      return clip((await session.read_file(args["path"])).decode("utf-8", "replace"))
    if name == "write_file":
      size = await session.write_file(args["path"], args["content"])
      return f"wrote {size} bytes to {args['path']}"
    if name == "mcp_search":
      if ctx.hub is None or not ctx.hub.ready:
        return "error: this task has no app tools"
      return clip(ctx.hub.search(args.get("query", "")))
    if name == "mcp_call":
      if ctx.hub is None or not ctx.hub.ready:
        return "error: this task has no app tools"
      raw = args.get("arguments") or "{}"
      try:
        arguments = json.loads(raw) if isinstance(raw, str) else raw
      except ValueError as exc:
        return f"error: arguments is not valid JSON ({exc})"
      if not isinstance(arguments, dict):
        return "error: arguments must be a JSON object"
      return clip(await ctx.hub.call(args["tool"], arguments))
    return f"error: there is no tool named {name}"
  except taskbridge.Cancelled:
    raise
  except taskbridge.TaskError as exc:
    return f"error: {exc}"
  except (KeyError, ValueError) as exc:
    return f"error: {type(exc).__name__}: {exc}"
  except Exception as exc:  # noqa: BLE001 - tool failures go back to the model
    return f"error: {type(exc).__name__}: {str(exc)[:400]}"


# ---------------------------------------------------------------------------
# Model calls
# ---------------------------------------------------------------------------
def get_client() -> openai.AsyncOpenAI:
  global _CLIENT
  if _CLIENT is None:
    # OPENAI_BASE_URL and OPENAI_API_KEY are set by the evaluator for every model.
    _CLIENT = openai.AsyncOpenAI(max_retries=5, timeout=1800)
  return _CLIENT


_CLIENT = None


async def recover(ctx: Ctx, messages: list[dict], exc: Exception, waits, deadline: float) -> bool:
  """Handles a failed model call; returns True to retry it."""
  status = getattr(exc, "status_code", None)
  if status == 400 and CONTEXT_FULL.search(str(exc)):
    if compact(messages, limit_tokens=max(20000, CONTEXT_TOKEN_LIMIT // 3)):
      await ctx.session.log("context full: compacted the transcript and retrying")
      return True
    return False
  wait = next(waits, None)
  if wait is None or not (status is None or status in (408, 409, 429) or status >= 500):
    return False
  remaining = deadline - time.monotonic()
  if remaining <= 2:
    return False
  wait = min(wait, max(1.0, remaining - 1))
  await ctx.session.log(f"model call failed ({str(exc)[:200]}); retry in {wait:.0f}s")
  await asyncio.sleep(wait)
  return True


async def call_model(ctx: Ctx, messages: list[dict], tools: list[dict] | None,
                     deadline: float, tool_choice: str = "auto", phase: str = "") -> tuple:
  """One model call with retries. Returns (reply_message_dict, finish_reason) or None."""
  if not ctx.budget.has_room():
    await ctx.session.log(f"[{phase}] token budget reached ({ctx.budget.line()}); skipping call")
    return None
  client = get_client()
  waits = iter(RETRY_WAITS)
  while True:
    remaining = deadline - time.monotonic()
    if remaining <= 1 or ctx.session.cancelled.is_set():
      return None
    compact(messages)
    kwargs = dict(model=MODEL, messages=marked(messages))
    if _REASONING_PARAM_OK and EFFORT:
      kwargs["reasoning_effort"] = EFFORT
    kwargs[_MAX_TOKENS_KEY] = MAX_OUTPUT_TOKENS
    if tools:
      kwargs["tools"] = tools
      kwargs["tool_choice"] = tool_choice
    try:
      reply = await asyncio.wait_for(
          client.chat.completions.create(**kwargs), remaining
      )
    except asyncio.TimeoutError:
      return None
    except openai.APIError as exc:
      dropped = adapt_400(exc)
      if dropped:
        await ctx.session.log(f"[{phase}] provider rejected {dropped}; retrying without it")
        continue
      if await recover(ctx, messages, exc, waits, deadline):
        continue
      raise
    if reply.usage:
      details = getattr(reply.usage, "prompt_tokens_details", None)
      prompt_tokens = reply.usage.prompt_tokens or 0
      completion_tokens = reply.usage.completion_tokens or 0
      cached = getattr(details, "cached_tokens", 0) or 0
      ctx.budget.add(prompt_tokens, completion_tokens, cached)
      await ctx.session.usage(MODEL, prompt_tokens, completion_tokens, cached)
    choice = reply.choices[0]
    message = choice.message
    turn = message.model_dump(exclude_none=True)
    if message.content:
      ctx.summary = message.content  # what taskbridge sends if the time runs out
    return turn, choice.finish_reason


async def agent(ctx: Ctx, system: str, messages: list[dict], tools: list[dict],
                deadline: float, phase: str, final: bool = False) -> str:
  """Runs the tool-calling loop on `messages` until the model answers without
  a tool call, the deadline passes, or the budget is spent. Returns the last
  text reply. Mutates `messages` in place (the transcript continues)."""
  nudges, head = 0, ""
  while True:
    if time.monotonic() >= deadline - 1 or ctx.session.cancelled.is_set():
      break
    got = await call_model(
        ctx, messages, tools, deadline,
        tool_choice="none" if final else "auto", phase=phase,
    )
    if got is None:
      break
    turn, finish = got
    text = head + (turn.get("content") or "")
    cut = finish == "length"
    if final or not turn.get("tool_calls"):
      if text and (not cut or final):
        return text
      if nudges >= MAX_NUDGES:
        return text
      nudges, head = nudges + 1, text
      if turn.get("content"):
        messages.append(turn)
      messages.append({
          "role": "user",
          "content": "Your reply was cut off; continue where it stopped.",
      })
      continue
    nudges, head = 0, ""
    messages.append(turn)
    for call in turn["tool_calls"]:
      fn = call.get("function") or {}
      await ctx.session.log(f"[{phase}] {fn.get('name')} {str(fn.get('arguments'))[:200]}")
      content = await run_tool(ctx, fn)
      messages.append({"role": "tool", "tool_call_id": call.get("id"), "content": content})
    left = ctx.left()
    if left is not None:
      messages[-1]["content"] += f"\n[{int(left // 60)} minutes left]"
    await ctx.session.log(f"[{phase}] budget {ctx.budget.line()}")
  return ctx.summary


# ---------------------------------------------------------------------------
# Deterministic steps: recon and the artifact gate
# ---------------------------------------------------------------------------
RECON_CMD = r"""
echo "== pwd =="; pwd
echo "== top level =="; ls -la 2>/dev/null | head -60
echo "== files (depth<=3, first 120) =="; find . -maxdepth 3 -type f 2>/dev/null | head -120
echo "== file types =="; find . -maxdepth 4 -type f 2>/dev/null | sed 's/.*\.//' | tr 'A-Z' 'a-z' | sort | uniq -c | sort -rn | head -20
echo "== python =="; python3 --version 2>&1
python3 - <<'PY' 2>/dev/null
import importlib
mods = ["numpy","scipy","pandas","openpyxl","docx","pptx","pdfplumber","pypdf","fitz","ezdxf","ifcopenshell","shapely","reportlab","matplotlib","sympy","PIL","cv2","xlsxwriter","odf","striprtf","tabula","camelot"]
have=[m for m in mods if importlib.util.find_spec(m)]
print("libs:", " ".join(have))
PY
echo "== disk =="; df -h . 2>/dev/null | tail -1
"""


def _json_literal(value) -> str:
  return json.dumps(value)


GATE_TEMPLATE = r"""
python3 - $1 <<'PY'
import collections, io, json, os, re, sys, zipfile, subprocess
payload = json.loads(sys.argv[1])
workdir = os.getcwd()
if isinstance(payload, dict):
    spec = payload.get('items') or []
    required_names = payload.get('required_names') or []
    workdir = payload.get('workdir') or workdir
else:
    spec = payload or []
    required_names = []
if spec and isinstance(spec[0], str):
    spec = [{'path': s, 'terms': []} for s in spec]

# Folders a planner-given relative path is resolved inside first (inputs, not answers).
SKIP_DIRS = {'templates', 'template', 'input', 'inputs', 'library', 'reference', 'references', 'project', 'projects', 'source', 'sources', 'fixtures', 'node_modules', '__pycache__', '.git'}
TEXT_EXT = ('.txt', '.md', '.csv', '.json', '.py', '.xml', '.dxf', '.yml', '.yaml', '.eml', '.html')
ZIP_TEXT_CAP = 2000000
WALK_CAP = 20000


def zip_text_of(zf, cap=ZIP_TEXT_CAP):
    # Text of every member: inner docx/xlsx/pptx XML or plain-text files.
    out, total = [], 0
    for n in zf.namelist():
        low = n.lower()
        try:
            data = zf.read(n)
        except Exception:
            continue
        piece = ''
        if low.endswith(('.docx', '.xlsx', '.pptx')):
            try:
                z2 = zipfile.ZipFile(io.BytesIO(data))
                parts = [re.sub(r'<[^>]+>', ' ', z2.read(k).decode('utf-8', 'replace'))
                         for k in z2.namelist()
                         if k.endswith('.xml') and ('document' in k or 'sheet' in k or 'sharedStrings' in k or 'slide' in k)]
                piece = ' '.join(parts)
            except Exception:
                piece = ''
        elif low.endswith(TEXT_EXT):
            piece = data[:cap].decode('utf-8', 'ignore')
        piece = piece[:max(0, cap - total)]
        out.append(piece)
        total += len(piece)
        if total >= cap:
            break
    return ' '.join(out)


def file_text(path, ext):
    try:
        if ext == '.zip':
            return zip_text_of(zipfile.ZipFile(path))
        if ext in ('.docx', '.xlsx', '.pptx'):
            z = zipfile.ZipFile(path)
            parts = [re.sub(r'<[^>]+>', ' ', z.read(n).decode('utf-8', 'replace'))
                     for n in z.namelist()
                     if n.endswith('.xml') and ('document' in n or 'sheet' in n or 'sharedStrings' in n or 'slide' in n)]
            return ' '.join(parts)
        if ext == '.fcstd':
            z = zipfile.ZipFile(path)
            return ' '.join(z.read(n).decode('utf-8', 'ignore') for n in z.namelist() if n.endswith('.xml'))[:ZIP_TEXT_CAP]
        with open(path, 'rb') as fh:
            return fh.read(2000000).decode('utf-8', 'ignore')
    except Exception:
        return ''


def coverage(path, ext, terms):
    # how many of the contract's must_include items appear in the deliverable text
    words = []
    for t in terms or []:
        ws = [w for w in re.findall(r'[A-Za-z0-9\uac00-\ud7a3]{3,}', str(t).lower())][:5]
        if ws:
            words.append((str(t), ws))
    if not words:
        return None
    low = file_text(path, ext).lower()
    if len(low) < 10:
        return None
    missing = [t for t, ws in words if not any(w in low for w in ws)]
    return len(words) - len(missing), len(words), missing


def all_names(root, cap=40000):
    # Every file basename under root (templates and lock files excluded).
    got, seen = set(), 0
    for r, ds, fs in os.walk(root):
        for f in fs:
            low = f.lower()
            if '_template.' in low or low.startswith('~$'):
                continue
            got.add(f)
        seen += len(fs)
        if seen >= cap:
            break
    return got


def resolve_rel(p):
    # A relative or basename-only deliverable path: workdir, then workdir/output, then by basename.
    cand = os.path.join(workdir, p)
    if os.path.exists(cand):
        return cand
    base = os.path.basename(p.rstrip('/'))
    if not base:
        return None
    pref = os.path.join(workdir, 'output', base)
    if os.path.exists(pref):
        return pref
    for r, ds, fs in os.walk(workdir):
        ds[:] = [d for d in ds if d.lower() not in SKIP_DIRS]
        if base in fs:
            return os.path.join(r, base)
    for extra in ('/app/output', '/app/tools/.apps_data'):
        cand2 = os.path.join(extra, base)
        if os.path.exists(cand2):
            return cand2
    return None


res = []
found_names = set()
for item in spec:
    p = item.get('path', '')
    terms = item.get('terms') or []
    orig = p
    is_dir = p.endswith('/')
    p = p.rstrip('/') or '/'
    if not os.path.isabs(p) and not os.path.exists(p):
        alt = resolve_rel(orig)
        if alt:
            p = alt
            is_dir = os.path.isdir(p)
    if not os.path.exists(p):
        res.append(('MISSING', orig, 'path does not exist')); continue
    if os.path.islink(p):
        res.append(('SYMLINK', p, 'grader may refuse symlinks; write a regular file')); continue
    if is_dir or os.path.isdir(p):
        n, size, exts = 0, 0, collections.Counter()
        for r, ds, fs in os.walk(p):
            for f in fs:
                fp = os.path.join(r, f)
                try:
                    size += os.path.getsize(fp)
                except OSError:
                    pass
                exts[os.path.splitext(f)[1].lower() or 'noext'] += 1
                found_names.add(f)
                n += 1
            if n >= WALK_CAP:
                break
        if n:
            top = ', '.join('%s=%d' % kv for kv in exts.most_common(6))
            res.append(('DIR', p, '%d files, %d bytes, ext: %s' % (n, size, top)))
        else:
            res.append(('EMPTY_DIR', p, 'folder has no files'))
        continue
    size = os.path.getsize(p)
    if size == 0:
        res.append(('EMPTY', p, 'file has 0 bytes')); continue
    ext = os.path.splitext(p)[1].lower()
    found_names.add(os.path.basename(p))
    note = ''
    try:
        if ext == '.zip':
            z = zipfile.ZipFile(p)
            bad = z.testzip()
            names = z.namelist()
            if bad is not None:
                res.append(('UNPARSEABLE', p, '%d bytes, zip bad entry %s' % (size, bad))); continue
            for m in names:
                found_names.add(os.path.basename(m.rstrip('/')))
            shown = ', '.join(names[:15]) + (' ...' if len(names) > 15 else '')
            note = 'zip ok, %d members: %s' % (len(names), shown)
        elif ext in ('.json',):
            json.load(open(p, encoding='utf-8'))
            note = 'valid JSON'
        elif ext in ('.yaml', '.yml'):
            try:
                import yaml; yaml.safe_load(open(p, encoding='utf-8'))
            except Exception: pass
            note = 'yaml present'
        elif ext in ('.csv',):
            lines = sum(1 for _ in open(p, encoding='utf-8', errors='replace'))
            note = f'{lines} lines'
        elif ext == '.py':
            r = subprocess.run([sys.executable, '-m', 'py_compile', p], capture_output=True, text=True)
            if r.returncode != 0:
                res.append(('UNPARSEABLE', p, f'{size} bytes, ' + r.stderr[-300:])); continue
            note = 'python compiles'
        elif ext in ('.docx', '.xlsx', '.pptx'):
            z = zipfile.ZipFile(p); bad = z.testzip()
            note = f'zip ok, {len(z.namelist())} parts' if bad is None else f'zip bad entry {bad}'
            if bad is not None:
                res.append(('UNPARSEABLE', p, note)); continue
        elif ext == '.fcstd':
            z = zipfile.ZipFile(p); bad = z.testzip()
            note = f'fcstd zip ok, {len(z.namelist())} parts' if bad is None else f'fcstd zip bad entry {bad}'
            if bad is not None:
                res.append(('UNPARSEABLE', p, note)); continue
        elif ext == '.pdf':
            with open(p, 'rb') as fh: head = fh.read(5)
            if not head.startswith(b'%PDF'):
                res.append(('UNPARSEABLE', p, 'NOT a PDF header')); continue
            note = 'pdf header ok'
        elif ext == '.ifc':
            with open(p, 'rb') as fh: head = fh.read(64)
            note = head[:30].decode('utf-8', 'replace').strip()
            if 'ISO-10303' not in head.decode('utf-8', 'replace') and not head.lstrip().startswith(b'ISO'):
                note += ' | WARNING: no ISO-10303 header'
        elif ext == '.dxf':
            with open(p, 'rb') as fh: head = fh.read(4096)
            low = head.lower()
            if b'section' in low or low.startswith(b'autocad binary dxf'):
                note = 'dxf header ok'
            else:
                res.append(('UNPARSEABLE', p, f'{size} bytes, no SECTION marker in a DXF')); continue
        else:
            with open(p, 'rb') as fh: head = fh.read(200)
            note = 'text' if all(b >= 9 for b in head) else 'binary'
    except Exception as e:
        res.append(('UNPARSEABLE', p, f'{size} bytes, {type(e).__name__}: {e}')); continue
    cov = coverage(p, ext, terms) if terms else None
    if cov is not None:
        got, total, missing = cov
        note += f' | contract coverage {got}/{total}'
        if missing and got == 0:
            res.append(('COVERAGE', p, f'{size} bytes, {note}; none of the contract items found: ' + '; '.join(missing[:3])))
            continue
        if missing:
            note += ' (missing: ' + '; '.join(missing[:4])[:300] + ')'
    res.append(('OK', p, f'{size} bytes, {note}'))

if required_names:
    found_names |= all_names(workdir)
    for extra in ('/app/output', '/app/tools/.apps_data'):
        if os.path.isdir(extra):
            found_names |= all_names(extra)
    for nm in required_names:
        if nm in found_names or os.path.basename(nm) in found_names:
            continue
        res.append(('NAMED_MISSING', nm, 'named in the task instruction but not found in the deliverables or anywhere in the workspace'))
for status, p, note in res:
    print(f'{status}\t{p}\t{note}')
PY
"""


async def run_gate(ctx: Ctx, deliverables: list) -> str:
  """Token-free artifact gate. Returns a short report."""
  if not deliverables:
    ctx.gate = "No deliverable paths were identified by the planner; check the task for its deliverables."
    return ctx.gate
  terms_by_path: dict[str, list] = {}
  for d in (ctx.contract or {}).get("deliverables") or []:
    if isinstance(d, dict) and d.get("path"):
      terms_by_path[str(d["path"])] = [str(x) for x in (d.get("must_include") or []) if str(x).strip()]
  spec = []
  for d in deliverables:
    path = d if isinstance(d, str) else (d.get("path") if isinstance(d, dict) else None)
    if not path:
      continue
    terms = terms_by_path.get(path) or (terms_by_path.get(path.rstrip("/")) or [])
    spec.append({"path": path, "terms": terms})
  # File names the instruction pins down (submission.zip members, a named memo):
  # the gate flags a deliverable that never received them.
  names = extract_required_names(getattr(ctx.session, "instruction", "") or "")
  payload = _json_literal({"items": spec, "required_names": names})
  # The shell-quoted JSON payload becomes the script's sys.argv[1] ($1).
  cmd = "set -u\n" + GATE_TEMPLATE.replace("$1", _sh_quote(payload))
  try:
    result = await ctx.session.exec(cmd, timeout_sec=120)
    out = (result.get("output") or "").strip()
  except taskbridge.Cancelled:
    raise
  except Exception as exc:  # noqa: BLE001
    out = f"GATE ERROR {type(exc).__name__}: {exc}"
  lines = [ln for ln in out.splitlines() if "\t" in ln]
  bad = [ln for ln in lines if not ln.startswith(("OK\t", "DIR\t"))]
  report = out[-4000:]
  verdict = "GATE: all deliverables present and parse." if lines and not bad else f"GATE: {len(bad)} problem(s) found."
  ctx.gate = f"{verdict}\n{report}"
  return ctx.gate


def _sh_quote(s: str) -> str:
  return "'" + s.replace("'", "'\"'\"'") + "'"


# ---------------------------------------------------------------------------
# Domain hints and named deliverables (from the 29-task dev-set metadata)
# ---------------------------------------------------------------------------
# The dev set spans four disciplines (civil 9, electrical 9, mechanical 7,
# structural 4). Each discipline reads its own files and trips on its own
# traps; a short hint picked from the instruction focuses the planner, worker
# and critic without putting any task text in the prompt.
DOMAIN_HINTS = {
    "structural": (
        "DOMAIN HINT (structural): the governing criteria PDF fixes the code edition and method "
        "(ASCE 7 wind/seismic, ACI, AISC); superseded revisions and studies of other buildings sit in "
        "the same tree, so check the revision status before using a value; keep kip vs kN and ASD vs "
        "LRFD explicit and report shears/forces as magnitudes when asked."
    ),
    "civil": (
        "DOMAIN HINT (civil/site): geotechnical reports, survey and site criteria govern; check "
        "psf/ksf/pcf, cubic yards vs metres, elevation datums and which revision is current; keep the "
        "constraint register aligned with the design basis and the schedule."
    ),
    "electrical": (
        "DOMAIN HINT (electrical): the project criteria and specs name the NEC edition and the owner "
        "standard; apply temperature and ground ampacity corrections, voltage drop, parallel sets and "
        "equipment-rating limits from the actual schedules; minimise the stated objective (e.g. "
        "installed cost) and record every constraint you relied on."
    ),
    "mechanical": (
        "DOMAIN HINT (mechanical): equipment schedules and simulation outputs (plain-text .ies/.idf/.sec "
        "files) hold the inputs; watch gpm vs m3/h, ftH2O/psi/kPa, tons vs kW/ton and design vs as-tested "
        "conditions; state the equipment revision and the acceptance criterion you compare against."
    ),
}
# Weighted keyword scores per discipline (3 = distinctive, 1 = shared word). A
# hint is given only when the top discipline clearly leads the runner-up; on
# the 29 dev instructions this abstains on mixed tasks instead of guessing.
_DOMAIN_KW = {
    "structural": (
        (3, re.compile(r"diaphragm|shear wall|roof deck|joist|girder|seismic|ASCE\s*7|ACI\s*318|AISC"
                       r"|base shear|collector|chord\b|lateral|eccentric", re.I)),
        (1, re.compile(r"drift|deck|moment frame", re.I)),
    ),
    "civil": (
        (3, re.compile(r"grading|drainage|stormwater|spillway|compaction|shoring|excavat|settlement|footing"
                       r"|foundation|aggregate pier|erosion|geotechnical|earthwork|land disturbance"
                       r"|capacity response", re.I)),
        (1, re.compile(r"survey|\bsite\b|permit", re.I)),
    ),
    "electrical": (
        (3, re.compile(r"\bNEC\b|feeder|ampacity|voltage drop|transformer|switchgear|interconnection|backfeed"
                       r"|energiz|busway|\bPDU\b|wire schedule|overcurrent|conduit|conductor|substation"
                       r"|grounding|inverter|solar|photo-?voltaic|utility service", re.I)),
        (1, re.compile(r"cable", re.I)),
    ),
    "mechanical": (
        (3, re.compile(r"HVAC|chiller|cooling|ASHRAE|combustion|pump|pipe|duct|ventilat|heat rejection"
                       r"|sprinkler|\bMEP\b|hydraulic|thermal|energy model|pressure drop|airflow|steam|fire", re.I)),
        (1, re.compile(r"\bflow\b", re.I)),
    ),
}


def domain_hint(instruction: str) -> str:
  """Picks a short discipline hint for the instruction ('' when the discipline is not clear-cut)."""
  text = instruction or ""
  scores = {
      d: sum(w * min(3, len(rx.findall(text))) for w, rx in parts)
      for d, parts in _DOMAIN_KW.items()
  }
  ranked = sorted(scores.values(), reverse=True)
  if ranked[0] < 3 or ranked[0] < 1.5 * ranked[1]:
    return ""
  best = max(scores, key=lambda d: scores[d])
  return DOMAIN_HINTS.get(best, "")


_NAME_TOKEN = (
    r"[A-Za-z0-9_][A-Za-z0-9_.\-]{0,80}\.(?:docx|xlsx|pptx|pdf|dxf|ifc|zip|csv|json|md|py|txt|xml|html)"
)
_NAMED_RE = re.compile(
    r"`(" + _NAME_TOKEN + r")`"
    r"|\b(?:named|save(?: it)? as|as)\s+[`'\"]?(" + _NAME_TOKEN + r")[`'\"]?",
    re.I,
)


def extract_required_names(instruction: str) -> list[str]:
  """File names the instruction pins down (`x.xlsx`, 'named X.docx', 'Save it as X.docx').

  The 12 checks tasks list their submission.zip members this way and the rubric
  tasks name their memo document in one sentence. The gate uses the list to
  flag a deliverable that never received a named file.
  """
  names: list[str] = []
  for m in _NAMED_RE.finditer(instruction or ""):
    name = (m.group(1) or m.group(2) or "").strip().strip("`'\"")
    if not name or "/" in name or "\\" in name:
      continue
    if name.lower() in ("task.md", "readme.md", "readme.txt"):
      continue
    if name not in names:
      names.append(name)
  return names


# ---------------------------------------------------------------------------
# Deliverable fallback extraction (used when the planner reply is unusable)
# ---------------------------------------------------------------------------
_PATH_RE = re.compile(r"(/[A-Za-z0-9_.\-/]+?\.(?:docx|xlsx|pptx|pdf|md|csv|json|yaml|yml|py|ifc|zip|txt|dxf|rvt))")


def guess_deliverables(instruction: str) -> list[str]:
  found = []
  for m in _PATH_RE.finditer(instruction or ""):
    p = m.group(1).rstrip(".,;:)")
    if p not in found:
      found.append(p)
  return found


def contract_paths(contract: dict, instruction: str) -> list[str]:
  paths = []
  for d in (contract or {}).get("deliverables") or []:
    if isinstance(d, dict) and d.get("path"):
      paths.append(str(d["path"]))
    elif isinstance(d, str):
      paths.append(d)
  if not paths:
    paths = guess_deliverables(instruction)
  return paths


# ---------------------------------------------------------------------------
# The task handler
# ---------------------------------------------------------------------------
async def solve(session) -> str:
  """Entry point called by taskbridge for each task connection."""
  left = session.time_left()
  total = min(left, DEFAULT_TOTAL_SEC) if left else DEFAULT_TOTAL_SEC
  ctx = Ctx(session=session, total=total)
  deadline_all = ctx.start + total - FINAL_RESERVE_SEC
  await session.log(
      f"site-verify-harness: model={MODEL} effort={EFFORT} time={total:.0f}s cap={TOKEN_BUDGET}"
  )
  try:
    if session.mcp_servers:
      ctx.hub = await MCPHub(session).start()
      await session.log("mcp: " + "; ".join(ctx.hub.notes))
    await _phases(ctx, deadline_all)
  except taskbridge.Cancelled:
    await session.log("cancelled: returning what we have")
  except Exception as exc:  # noqa: BLE001
    await session.log(f"harness error: {type(exc).__name__}: {str(exc)[:500]}")
    print(traceback.format_exc(), flush=True)
  finally:
    await session.log(f"site-verify-harness done: {ctx.budget.line()}")
  final = (ctx.summary or "").strip()
  if not final:
    final = _fallback_summary(ctx)
  return final


async def _phases(ctx: Ctx, deadline_all: float) -> None:
  session = ctx.session
  instruction = session.instruction
  workdir = session.workdir

  # ---- 1. RECON (no model call) -------------------------------------------
  recon = ""
  try:
    r = await session.exec(RECON_CMD, timeout_sec=120)
    recon = (r.get("output") or "")[-6000:]
  except taskbridge.Cancelled:
    raise
  except Exception as exc:  # noqa: BLE001
    recon = f"(recon failed: {exc})"

  mcp_note = ctx.mcp_note()
  shares = phase_shares(ctx.hub is not None and ctx.hub.ready)
  hint_note = ("\n\n" + domain_hint(instruction)).rstrip()
  await session.log(f"phase: recon ({len(recon)} chars){' | domain hint' if hint_note else ''}")

  # ---- 2. PLAN (read-only) ------------------------------------------------
  plan_deadline = min(ctx.at(shares["plan"]), deadline_all)
  plan_messages = [
      {"role": "system", "content": PLANNER_SYSTEM.format(workdir=workdir) + mcp_note + hint_note},
      {"role": "user", "content": f"TASK INSTRUCTION:\n{instruction}\n\nRECON SWEEP OF {workdir}:\n{recon}\n\nReturn the JSON contract only."},
  ]
  await session.log("phase: plan")
  plan_text = await agent(ctx, "", plan_messages, READ_ONLY_TOOLS, plan_deadline, "plan", final=False)
  # A second chance: the planner may have explored instead of answering JSON.
  contract = parse_json_object(plan_text)
  if contract is None and ctx.budget.has_room() and time.monotonic() < plan_deadline - 5:
    plan_messages.append({
        "role": "user",
        "content": "Reply now with ONLY the JSON object for the contract (deliverables, given, codes, risks, steps).",
    })
    plan_text = await agent(ctx, "", plan_messages, None, plan_deadline, "plan", final=True)
    contract = parse_json_object(plan_text) or {}
  elif contract is None:
    contract = {}
  ctx.contract = contract
  paths = contract_paths(contract, instruction)
  await session.log(f"contract deliverables: {paths}")
  if not paths:
    paths = guess_deliverables(instruction)
  contract_text = json.dumps(contract, ensure_ascii=False)[:6000] if contract else "(no machine-readable contract; read the task yourself)"
  contract_brief = _contract_brief(ctx, paths)

  # ---- 3. WORK ------------------------------------------------------------
  work_deadline = min(ctx.at(shares["work"]), deadline_all)
  await session.log("phase: work")
  work_messages = [
      {"role": "system", "content": WORKER_SYSTEM.format(workdir=workdir) + mcp_note + hint_note},
      {"role": "user", "content": f"TASK INSTRUCTION:\n{instruction}\n\nDELIVERABLE CONTRACT (from the planner; verify it against the task files and correct it where it is wrong):\n{contract_text}\n\n{contract_brief}\n\nRECON SWEEP:\n{recon}\n\nBegin. Write a complete first deliverable early, then refine."},
  ]
  await agent(ctx, "", work_messages, ctx.tools, work_deadline, "work", final=False)

  # ---- 4. GATE + 5. CRITIC/FIX rounds ------------------------------------
  gate_report = await run_gate(ctx, paths)
  await session.log(gate_report[:2000])

  critic_deadlines = [ctx.at(shares["critic1"]), ctx.at(shares["critic2"]), deadline_all]
  fix_deadlines = [ctx.at(shares["fix1"]), ctx.at(shares["fix2"]), deadline_all]
  for round_no in range(MAX_FIX_ROUNDS):
    if not ctx.budget.has_room() or time.monotonic() >= deadline_all - 30:
      break
    critic_deadline = min(critic_deadlines[min(round_no, len(critic_deadlines) - 1)], deadline_all)
    fix_deadline = min(fix_deadlines[min(round_no, len(fix_deadlines) - 1)], deadline_all)
    await session.log(f"phase: critic{round_no + 1}")
    critic_messages = [
        {"role": "system", "content": CRITIC_SYSTEM.format(workdir=workdir) + mcp_note + hint_note},
        {"role": "user", "content": f"TASK INSTRUCTION:\n{instruction}\n\nDELIVERABLE CONTRACT:\n{contract_text}\n\nARTIFACT GATE REPORT:\n{gate_report}\n\nENGINEER'S LAST SUMMARY:\n{ctx.summary[:3000]}\n\nNow verify the deliverables on disk and reply with the JSON verdict only."},
    ]
    verdict_text = await agent(ctx, "", critic_messages, READ_ONLY_TOOLS, critic_deadline, f"critic{round_no + 1}", final=False)
    verdict = parse_json_object(verdict_text)
    if verdict is None:
      verdict = {"verdict": "revise" if verdict_text and verdict_text.strip().upper() != "PASS" else "pass",
                 "gaps": [{"deliverable": "", "severity": "medium", "gap": (verdict_text or "")[:1500]}]}
    gaps = verdict.get("gaps") or []
    ok = str(verdict.get("verdict", "")).lower() == "pass" or not gaps
    await session.log(f"critic{round_no + 1}: verdict={verdict.get('verdict')} gaps={len(gaps)}")
    if ok:
      break
    gap_text = json.dumps(gaps, ensure_ascii=False, indent=1)[:6000]
    work_messages.append({
        "role": "user",
        "content": (
            f"INDEPENDENT REVIEW ROUND {round_no + 1} found these gaps. Fix every high and medium gap now, "
            "re-verify with code, and re-open the deliverables afterwards:\n"
            f"{gap_text}\n\nARTIFACT GATE REPORT (before this round):\n{gate_report}"
        ),
    })
    await session.log(f"phase: fix{round_no + 1}")
    await agent(ctx, "", work_messages, ctx.tools, fix_deadline, f"fix{round_no + 1}", final=False)
    gate_report = await run_gate(ctx, paths)
    await session.log(gate_report[:2000])

  # ---- 6. FINAL summary (no tools) ---------------------------------------
  final_deadline = ctx.start + ctx.total - 5
  await session.log("phase: final")
  final_messages = [
      {"role": "system", "content": FINAL_SYSTEM},
      {"role": "user", "content": f"TASK (first 4000 chars):\n{instruction[:4000]}\n\nDELIVERABLES (from the contract):\n{json.dumps(paths, ensure_ascii=False)}\n\nARTIFACT GATE REPORT:\n{gate_report[:2000]}\n\nENGINEER'S LAST SUMMARY:\n{(ctx.summary or '')[:3000]}\n\nWrite the closing summary now."},
  ]
  text = await agent(ctx, "", final_messages, None, min(final_deadline, time.monotonic() + 300), "final", final=True)
  if text and text.strip():
    ctx.summary = text.strip()
  if not ctx.summary:
    ctx.summary = _fallback_summary(ctx)


def _contract_brief(ctx: Ctx, paths: list[str]) -> str:
  contract = ctx.contract or {}
  lines = ["YOUR DELIVERABLE CHECKLIST (the grader reads only these paths):"]
  if paths:
    for p in paths:
      lines.append(f"  - {p}")
  else:
    lines.append("  (none identified: re-read the task for the exact deliverable paths)")
  if contract.get("deliverables"):
    for d in contract["deliverables"]:
      if isinstance(d, dict):
        items = d.get("must_include") or []
        if items:
          lines.append(f"    * {d.get('path')} must include: " + "; ".join(str(x) for x in items)[:900])
  for key, label in (("codes", "CODES / EDITIONS TO APPLY"), ("risks", "RISKS THE PLANNER FLAGGED")):
    vals = contract.get(key)
    if isinstance(vals, list) and vals:
      lines.append(label + ": " + "; ".join(str(v) for v in vals)[:900])
  return "\n".join(lines)


def _fallback_summary(ctx: Ctx) -> str:
  paths = contract_paths(ctx.contract or {}, "")
  body = "; ".join(paths) if paths else "(no deliverable path recorded)"
  gate = (ctx.gate or "").splitlines()[0] if ctx.gate else ""
  return f"Task closed without a model-written summary. Deliverable paths: {body}. {gate}".strip()
