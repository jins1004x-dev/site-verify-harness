# site-verify-harness: a deterministic gate and an independent critic for engineering agents

**GitHub repository:** ⟨REPO_URL⟩ · **Commit:** ⟨40-CHAR-SHA⟩ · **Team:** ⟨TEAM_NAME⟩
**Entry name:** `site-verify-harness` · **Stage 2 `model_api`:** `google-cloud/gemini-helium`

## Headline finding

⟨HEADLINE⟩ *Template, to be completed from the dev run:* on the 29 public dev tasks our harness scored
⟨SCORE_TARGET⟩ with `google-cloud/gemini-helium` at a mean cost of ⟨COST⟩ per task. The single largest
gain came not from a better prompt but from a **token-free, deterministic artifact gate** that re-checks every
requested deliverable path, format and parse before any model is asked to review the work: it removed
⟨N_GATE_SAVED⟩ task-zeroes caused by missing or malformed deliverables. An independent, fresh-context critic
that recomputes numbers added ⟨DELTA_CRITIC⟩ mean score at ⟨CRITIC_COST_SHARE⟩ of the budget.

---

## 1. What the harness is

`site-verify-harness` is an open-source (Apache-2.0) agent harness that runs as a WebSocket server
(`serve.py`) over the competition protocol (`taskbridge.py`), with all logic in `harness.py`. For every task it
runs seven phases inside the 6-hour, 100M-token envelope:

1. **Recon** – one shell sweep of the task folder (file types, Python libraries, disk, MCP app servers). No model
   call: it orients the planner for free.
2. **Planner** – a read-only agent (only `bash` and `read_file`) inspects the sources and returns a JSON
   **deliverable contract**: exact paths, formats, the asked items for each deliverable, codes/editions cited by the
   task, and domain risks. The contract is carried into every later phase so a sub-question cannot be forgotten.
3. **Worker** – the engineer loop with `bash`, `read_file`, `write_file`, and, when the task serves applications
   over MCP, two bridge tools `mcp_search` / `mcp_call`. The prompt enforces an engineering order: checklist →
   read sources → cite code clause → compute with code and dimensional units → write a complete deliverable
   early → re-open and verify.
4. **Artifact gate** (deterministic, zero tokens) – a Python check run in the task container verifies that each
   contract path exists, is a regular non-empty file (not a symlink), and parses in its format: JSON/YAML load,
   CSV line count, `py_compile`, DOCX/XLSX zip integrity, PDF header + `%PDF`, IFC header. It also measures
   **contract coverage**: how many of the planner's `must_include` items appear in the deliverable's extracted
   text (a `COVERAGE` finding when none does). A failure here is the cheapest possible signal in the harness.
5. **Critic** – a fresh conversation (task + contract + gate report + the worker's summary) with read-only tools.
   It opens every deliverable, recomputes the key numbers with Python, and hunts the documented failure modes:
   misread drawing callout, wrong code clause or edition, unit error, missing sub-answer, early stop, placeholder
   text, table-vs-text inconsistency. It replies with one JSON verdict and a ranked gap list.
6. **Fix rounds** – the worker resumes its own transcript with the gap list, up to two rounds; the gate re-runs
   after each round, and the second critic pass only sees what changed.
7. **Final summary** – a tools-off call writes the ≤220-word closing summary (deliverables, paths, key results,
   assumptions) that rubric judges read alongside the files.

**Figure 1** (`figures/fig1_architecture.png`) shows the data flow: task container ↔ evaluator ↔ harness, and the
harness's only outbound host, the model endpoint behind the egress proxy.

Two budget guards keep the harness inside the Stage 2 envelope. Wall-clock shares (plan ≤6%, work ≤55%, critic
≤68%, fix ≤80/95%, final reserve 90 s) guarantee a `done` frame before `agent_timeout_sec`. Token accounting
counts **input + output including cache reads** against a soft cap of 85M (reserve 1.5M for the summary), and the
transcript is compacted (old tool results shortened, then old steps dropped whole, never splitting an assistant
tool call from its results) above ~130k estimated tokens. The MCP tool catalog of the app tasks can exceed
500 KB; it never enters the context — `mcp_search` returns only the scored top-12 tools with argument names and
`mcp_call` runs one by name. Prompt caching marks are applied for Claude models; the harness is model-agnostic
(OpenAI Chat Completions for all 14 sponsored models, per-family reasoning effort default).

### The dev set this harness was built against (public metadata)

The organiser's public kit (`eval/dev_set.yaml`) and docs describe the 29 public dev tasks as: **civil 9,
electrical 9, mechanical 7, structural 4**; graded by programmatic `checks` (12), an expert `rubric` judged by
an LLM (14), or both (3); **14 tasks also grade the closing `final_message`**; and **12 rubric tasks run in a
world environment that serves project applications (email, documents, spreadsheets, CAD) over MCP**. The
deliverable shapes are few but strict. Twelve `checks` tasks ask for one archive, `output/submission.zip`,
holding a small set of named members (workbooks with a fixed sheet-and-column schema, DXF plans, calculation
PDFs, registers); two rubric tasks name a single Word memo; the MCP tasks leave documents and mail inside the
apps. Every task gets the same 6-hour limit and 2–4 CPUs / 4–12 GB RAM. Each shape drove one harness decision:
the gate opens archives and looks for the named members, caps its walk over directory deliverables (the world
folders hold thousands of files), the MCP catalog is offloaded, and the final reserve is 120 s because half the
dev set grades the closing summary.

---

## 2. Insight and failure analysis (criterion 1, 25 pts)

*This section is a template. Every number below must be replaced by the dev-run result; delete any hypothesis
that was not tested.*

| # | Change tested | Dev mean score | Δ | Cost Δ | Verdict |
|---|---|---|---|---|---|
| A | `minimal`-style single loop (baseline) | ⟨A_BASE⟩ | — | — | — |
| B | + planner contract (phases 1–2) | ⟨A_PLAN⟩ | ⟨A_PLAN-Δ⟩ | ⟨⟩ | ⟨⟩ |
| C | + deterministic artifact gate | ⟨A_GATE⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ |
| D | + independent critic and fix rounds | ⟨A_CRITIC⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ |
| E | idea that failed: ⟨IDEA_THAT_FAILED⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ | dropped |

**Failure taxonomy.** After the run, trajectories were labelled into the categories of Figure 3 (⟨CATEGORIES⟩).
The three most common were ⟨TOP1⟩ (⟨n⟩ tasks), ⟨TOP2⟩ (⟨n⟩), ⟨TOP3⟩ (⟨n⟩). *One concrete failure to teach:* ⟨quote a
real trajectory: the prompt cue, the wrong step, what the gate or critic caught, and the fix that made it pass⟩.

---

## 3. Engineering reasoning (criterion 2, 25 pts)

*Template: replace the task id and the quoted behaviour with one real dev task.*

We walk through **`⟨TASK_ID⟩`** (⟨TITLE⟩, graded by ⟨checks|rubric|checks-judge⟩) and compare the agent's
trajectory with a licensed engineer's workflow on the same request.

| Licensed engineer step | What the harness did | Held up / shortcut |
|---|---|---|
| Read the full instruction, list every deliverable | ⟨⟩ | ⟨⟩ |
| Read drawings/notes/tables before computing | ⟨⟩ | ⟨⟩ |
| Identify code edition and clause | ⟨⟩ | ⟨⟩ |
| Compute, units dimensionally checked | ⟨⟩ | ⟨⟩ |
| Independent check of the governing number | ⟨⟩ | ⟨⟩ |
| Issue the deliverable in the requested format | ⟨⟩ | ⟨⟩ |

The domain skills that separated pass from failure on this task were ⟨SKILLS⟩. *Example:* ⟨a concrete
number the critic recomputed and found wrong, or a callout the worker misread⟩.

---

## 4. Cross-model generalizability (criterion 3, 15 pts)

*Template: fill from runs of the same harness on the same 29 tasks. The Stage 2 entry declares the single target
model in `submission.yaml`.*

| Model | Family | Mean dev score | Mean tokens/task | Mean cost/task | Notes |
|---|---|---|---|---|---|
| `google-cloud/gemini-helium` | Gemini | ⟨⟩ | ⟨⟩ | ⟨⟩ | Stage 2 target |
| ⟨MODEL_2⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ |
| ⟨MODEL_3⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ | ⟨⟩ |

Which changes helped every model: ⟨⟩. Which helped one only: ⟨⟩. How model choice shifted accuracy and token
cost: ⟨⟩.

---

## 5. Efficiency and scaling (criterion 4, 20 pts)

**Figure 2** (`figures/fig2_score_vs_cost.png`) plots dev score against compute budget: per-task score versus
tokens, and the running mean score as tasks are added cheapest-first (the cumulative-spend curve).

⟨EFFICIENCY_PARAGRAPH: where the curve plateaus, the cost of the critic rounds as a share of total spend, what
the plateau says about remaining headroom — e.g. "the last ⟨x⟩% of the budget bought ⟨y⟩ mean score, so the
remaining headroom is in domain coverage rather than more turns"⟩.

Harness-side scaling decisions: ⟨⟩ (e.g. fix rounds capped at 2; critic re-runs only on failure; gate costs zero
tokens; MCP catalog offloaded).

---

## 6. Clarity and visuals (criterion 5, 15 pts)

**Figure 3** (`figures/fig3_failure_breakdown.png`) breaks the dev-set outcome down by discipline and failure
mode. For a reader without a civil, mechanical or electrical background: each task asks for one project
deliverable (a calculation package, a design review, a drawing, a technical memo) graded from 0 to 1 by
automated checks, an LLM rubric judge, or both; a task that is not finished by the deadline scores 0.

Three required figures: (1) architecture — Figure 1; (2) score vs cost — Figure 2; (3) failure breakdown —
Figure 3. Cover image: the same architecture diagram.

---

## 7. Reproducibility and disclosure

⟨DISCLOSURE: which model generated `artifacts/`, which model and judge produced the dev scores, any shortened
per-task timeouts, which tasks (if any) were omitted because of hardware limits, and the commit that produced
the artifacts. The organiser FAQ requires stating an open-weight or custom local judge (`JUDGE_MODEL`) here if
one was used.⟩

Code: `submission.yaml`, `serve.py`, `harness.py`, `taskbridge.py` (competition sample, Apache-2.0), `artifacts/`
(29 dev tasks, written by `eval/run.py`), `.github/workflows/kit_check.yml` (CI kit checks), `tools/` (figures).

---

<!--
PLACEHOLDER LEGEND — delete this block before submission.
Word budget: the whole document must be <= 2,000 words (Kaggle Writeup field).
Fill rules: no number may be written before it exists in runs/*/results.json; a missing task is reported as
omitted, never estimated. `python tools/wordcount.py writeup_draft.md` prints the current count.
-->
