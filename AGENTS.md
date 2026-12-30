# AGENTS.md — instructions for a coding agent working on this entry

Condensed from the organiser page `ple-bench.com/competition/agents` for this repository.

You are helping build and check an entry for the PLE harness competition
(https://www.kaggle.com/competitions/physical-engineerings-last-exam). An entry is one
GitHub commit of this repository: `submission.yaml`, `serve.py`, `harness.py`, an
Apache-2.0 or MIT `LICENSE`, and the unpacked `artifacts/` that `eval/run.py` wrote from
the 29 public dev tasks.

## Layout

- `serve.py` — WebSocket server started by `serve`; hands each task session to `harness.solve`.
- `harness.py` — the agent loop (recon → plan → work → artifact gate → critic → fix → final).
- `taskbridge.py` — the competition protocol (sample code, Apache-2.0; do not edit).
- `tools/` — architecture and result figures, word count.
- `tests/` — mock evaluator/model/MCP end-to-end tests (no Docker, no API key).
- `.github/workflows/kit_check.yml` — CI that runs the kit on a Docker-equipped runner.

## Rules that must not be broken

- `submission.yaml` allows only `name`, `model_api`, `model_base_url`, `install`, `serve`, `env`.
  `model_api` must be one of the Google-sponsored `google-cloud/<id>` models for submission.
  Never put an API key in the repo or in `env`; the evaluator injects the key.
- `install` runs as root in a clean `debian:bookworm` image with internet; only `/opt/harness` survives.
  `serve` runs as uid 1000 with a read-only `/opt/harness`, 2 CPUs, 4 GB RAM.
- The serve container reaches only the model endpoint (egress proxy). No web search, no other hosts.
- Protocol: one WebSocket per task on `0.0.0.0:$PORT`, UTF-8 JSON frames ≤16 MiB, ≤8 concurrent
  requests, end with `done` (with a clear `final_message`) before `agent_timeout_sec`.
- `artifacts/` is written only by `eval/run.py`. Never create or edit it by hand; never fake outputs.
  Changing the harness requires re-running the dev set and committing everything together.
- Models: never set temperature/top_p/top_k/thinking budget or forced tool choice for Claude Opus 5.5.
  Provider-hosted tools (web search, code execution) are rejected with HTTP 400.
- Stage 2: 6 h wall clock and a 100M-token cap per task (input + output, cache reads included).
  `harness.py` keeps a soft cap (`TOKEN_BUDGET`, default 85M) and time-share deadlines — keep them.

## Checks (in order)

```bash
python -m pytest -q tests/                 # protocol E2E with mock evaluator/model/MCP
cd <ple kit clone> && uv run python -m kit validate <this repo>
uv run python -m kit artifacts <this repo> # after artifacts/ exists
uv run python -m kit check <this repo> --cancel-test   # needs Docker + a model key; see workflow
uv run python eval/run.py <this repo>      # dev set -> artifacts/ (needs Docker, HF_TOKEN, judge)
```

Local kit checks against a personal model (`gemini/<id>`, `openai/<id>`) are allowed for dev by the
organiser FAQ; switch `model_api` back to the sponsored `google-cloud/<id>` before committing, and say
in the Writeup which model and judge produced the artifacts. A local-only entry never prints
`ready to submit`; that is expected.

## After a dev run

1. `python tools/make_figures.py --run runs/<run>` → `figures/fig2_score_vs_cost.png`, `fig3_failure_breakdown.png`, `run_summary.md`.
2. Label failures into `figures/failure_labels.json` (task id → list of modes) and re-run the figure tool.
3. Fill every `⟨…⟩` placeholder in `writeup_draft.md` with numbers that exist in `results.json`; delete the placeholder legend; `python tools/wordcount.py writeup_draft.md` must print ≤ 2000.
4. Commit harness + artifacts together; paste repo URL and the 40-character commit SHA into the Writeup header.
