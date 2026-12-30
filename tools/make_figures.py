#!/usr/bin/env python3
"""Builds the two result figures of the Writeup from eval/run.py output.

  Figure 2  score vs cost (per task, and cumulative mean score vs budget)
  Figure 3  dev-set failure breakdown (by discipline and, when labelled, by
            failure mode)

Usage:
  python tools/make_figures.py --run runs/site-verify-20270102-1200 \
      [--run runs/<other model run> ...] [--labels figures/failure_labels.json]

`--run` points at a run folder made by `uv run python eval/run.py` (the folder
holding results.json). `--labels` is an optional JSON map
  {"<task-id>": "unit error", ...}
written by the team after reading the trajectories (see PROJECT_PLAN.md,
"failure taxonomy"). Without it, Figure 3 shows the by-discipline breakdown.

  python tools/make_figures.py --self-test   # renders from a synthetic run in /tmp
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
META = json.loads((ROOT / "tools" / "dev_set_meta.json").read_text())
PRICES = {
    "gemini-4-carbon": (4.00, 20.00, 0.20), "gemini-4-neon": (3.00, 15.00, 0.15),
    "gemini-4-hydrogen": (1.50, 7.50, 0.075), "gemini-4-argon": (4.00, 20.00, 0.20),
    "gemini-helium": (1.50, 7.50, 0.075), "gemini-3.8-flash": (1.50, 7.50, 0.15),
    "gemini-3.1-pro-preview": (2.00, 12.00, 0.20), "gemma-4-26b": (0.15, 0.60, 0.015),
    "claude-opus-5-6": (4.00, 20.00, 0.20), "claude-sonnet-5-6": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20), "gpt-oss-120b": (0.09, 0.36, 0.0),
    "glm-5.2": (1.40, 4.40, 0.14), "llama-4-maverick": (0.35, 1.15, 0.0),
}
DOMAIN_COLOR = {
    "Structural engineering": "#1e4e79", "Civil engineering": "#1e6b3a",
    "Electrical engineering": "#8a5a00", "Mechanical engineering": "#9b2226",
}
DOMAIN_SHORT = {"Structural engineering": "Structural", "Civil engineering": "Civil",
                "Electrical engineering": "Electrical", "Mechanical engineering": "Mechanical"}


def bare_model(model: str) -> str:
  return str(model or "").split("/")[-1]


def task_cost(model: str, tokens: dict | None) -> float:
  price = PRICES.get(bare_model(model))
  if not price or not tokens:
    return 0.0
  p_in, p_out, p_cache = price
  i = tokens.get("input") or 0
  c = tokens.get("cache") or 0
  o = tokens.get("output") or 0
  return (max(0, i - c) * p_in + c * p_cache + o * p_out) / 1_000_000


def load_run(run_dir: Path) -> dict:
  data = json.loads((run_dir / "results.json").read_text())
  model = data.get("model") or bare_model(data.get("submission", ""))
  rows = []
  for t in data.get("tasks", []):
    toks = t.get("tokens") or {}
    rows.append({
        "id": t["id"],
        "score": float(t.get("score") or 0.0),
        "measured": bool(t.get("measured")),
        "status": t.get("status", ""),
        "seconds": t.get("seconds") or 0.0,
        "tokens": toks,
        "total_tokens": (toks.get("input") or 0) + (toks.get("output") or 0),
        "cost_usd": task_cost(model, toks),
        "model": bare_model(model),
        "grading": META["tasks"].get(t["id"], {}).get("grading", "?"),
        "domain": META["tasks"].get(t["id"], {}).get("domain", "?"),
    })
  return {"name": data.get("submission", run_dir.name), "model": bare_model(model),
          "score": float(data.get("score") or 0.0), "rows": rows, "judge": data.get("judge_model", "")}


def fig2(runs: list[dict], out: Path):
  fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.6))
  ax = axes[0]
  for r in runs:
    xs = [max(row["total_tokens"], 1) for row in r["rows"] if row["measured"]]
    ys = [row["score"] for row in r["rows"] if row["measured"]]
    cs = [DOMAIN_COLOR.get(row["domain"], "#333") for row in r["rows"] if row["measured"]]
    ax.scatter(xs, ys, s=46, c=cs, alpha=0.85, edgecolor="white", linewidth=0.6,
               label=f"{r['model']} (mean {r['score']:.3f})")
    ax.axhline(r["score"], color="#888", linestyle="--", linewidth=1.0)
  ax.set_xscale("log")
  ax.set_ylim(-0.03, 1.03)
  ax.set_xlabel("tokens per task (input + output, log scale)")
  ax.set_ylabel("dev task score (0-1)")
  ax.set_title("Per-task score vs token budget")
  handles = [plt.Line2D([], [], marker="o", linestyle="", color=c, label=DOMAIN_SHORT.get(d, d))
             for d, c in DOMAIN_COLOR.items()]
  h, l = ax.get_legend_handles_labels()
  ax.legend(h + handles, l + [x.get_label() for x in handles], fontsize=7.5, loc="lower right")

  ax = axes[1]
  for r in runs:
    rows = sorted([x for x in r["rows"] if x["measured"]], key=lambda x: x["cost_usd"])
    cum, total, xs, ys = 0.0, 0.0, [], []
    for row in rows:
      total += row["cost_usd"]
      cum += row["score"]
      xs.append(total)
      ys.append(cum / len(xs))
    if xs:
      ax.plot([0] + xs, [0] + ys, marker="o", markersize=3,
              label=f"{r['model']} (total ${xs[-1]:.2f}, mean {ys[-1]:.3f})")
  ax.set_xlabel("cumulative dev-set cost (USD, locked Stage-2 prices)")
  ax.set_ylabel("running mean score of tasks covered")
  ax.set_title("Score gain vs cumulative spend (tasks added cheapest first)")
  ax.grid(alpha=0.25)
  ax.legend(fontsize=7.5, loc="lower right")
  fig.suptitle("Figure 2  score vs cost on the 29 public dev tasks", fontsize=12, fontweight="bold")
  fig.tight_layout(rect=(0, 0, 1, 0.96))
  fig.savefig(out / "fig2_score_vs_cost.png", dpi=170)
  plt.close(fig)


def fig3(runs: list[dict], labels: dict | None, out: Path):
  fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.2))
  r = runs[0]
  domains = [d for d in DOMAIN_COLOR if any(x["domain"] == d for x in r["rows"])]
  ax = axes[0]
  bottoms = [0] * len(domains)
  buckets = [("full pass (>=0.9)", lambda s: s >= 0.9, "#1e6b3a"),
             ("partial (0 < s < 0.9)", lambda s: 0 < s < 0.9, "#c98a00"),
             ("zero", lambda s: s <= 0, "#9b2226")]
  for name, test, color in buckets:
    counts = [sum(1 for x in r["rows"] if x["domain"] == d and test(x["score"])) for d in domains]
    ax.bar([DOMAIN_SHORT[d] for d in domains], counts, bottom=bottoms, color=color, label=name)
    bottoms = [b + c for b, c in zip(bottoms, counts)]
  ax.set_ylabel("tasks")
  ax.set_title(f"Dev-set outcome by discipline ({r['model']})")
  ax.legend(fontsize=8)

  ax = axes[1]
  if labels:
    cats: dict[str, int] = {}
    for row in r["rows"]:
      if row["score"] < 0.999:
        for c in labels.get(row["id"], ["unlabelled"]):
          cats[c] = cats.get(c, 0) + 1
    items = sorted(cats.items(), key=lambda kv: kv[1])
    ax.barh([k for k, _ in items], [v for _, v in items], color="#8a5a00")
    ax.set_xlabel("tasks affected (multi-label)")
    ax.set_title("Failure modes (from trajectory review)")
  else:
    ax.axis("off")
    ax.text(0.5, 0.5, "Failure taxonomy not labelled yet.\nWrite figures/failure_labels.json after\nreading the run trajectories\n(task-id -> [failure modes]) and re-run.",
            ha="center", va="center", fontsize=10, color="#5b6770")
  fig.suptitle("Figure 3  dev-set failure breakdown", fontsize=12, fontweight="bold")
  fig.tight_layout(rect=(0, 0, 1, 0.95))
  fig.savefig(out / "fig3_failure_breakdown.png", dpi=170)
  plt.close(fig)


def summary_table(runs: list[dict], out: Path):
  lines = ["# Run summary (generated by tools/make_figures.py)", "",
           "| task | discipline | grading | " + " | ".join(f"{r['model']} score | tokens | cost $" for r in runs) + " |",
           "|---|---|---|" + "---|---| ---|" * len(runs)]
  by_run = [{row["id"]: row for row in r["rows"]} for r in runs]
  for tid, meta in META["tasks"].items():
    cells = []
    for m in by_run:
      row = m.get(tid)
      cells.append(f"{row['score']:.3f} | {row['total_tokens']:,} | {row['cost_usd']:.3f}" if row else "- | - | -")
    lines.append(f"| {tid} | {DOMAIN_SHORT.get(meta['domain'], meta['domain'])} | {meta['grading']} | " + " | ".join(cells) + " |")
  lines.append("")
  lines.append("| model | mean score | total cost $ | judge |")
  lines.append("|---|---|---|---|")
  for r in runs:
    total = sum(x["cost_usd"] for x in r["rows"])
    lines.append(f"| {r['model']} | {r['score']:.4f} | {total:.2f} | {r['judge']} |")
  (out / "run_summary.md").write_text("\n".join(lines) + "\n")
  print(f"wrote {out / 'run_summary.md'}")


def self_test():
  tmp = Path(tempfile.mkdtemp(prefix="make_figures_selftest_"))
  tasks = []
  for i, (tid, meta) in enumerate(list(META["tasks"].items())):
    tasks.append({"id": tid, "score": round([0.0, 0.35, 0.81, 1.0][i % 4], 4), "measured": True,
                  "status": "ok", "seconds": 900,
                  "tokens": {"input": 300000 + 50000 * i, "cache": 200000 + 40000 * i, "output": 9000 + i}})
  (tmp / "results.json").write_text(json.dumps({
      "submission": "site-verify-harness", "model": "gemini-helium", "score": 0.55, "complete": True,
      "judge_model": "claude-opus-5-5", "tasks": tasks}))
  run = load_run(tmp)
  out = tmp / "figures"
  out.mkdir()
  fig2([run], out)
  fig3([run], {"data-hall-mep-routing": ["geometry/clash"], "foundation-strategy": ["unit error", "code clause"]}, out)
  summary_table([run], out)
  print("self-test OK:", sorted(p.name for p in out.iterdir()))


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("--run", action="append", default=[], help="run folder holding results.json")
  ap.add_argument("--labels", default=str(ROOT / "figures" / "failure_labels.json"))
  ap.add_argument("--out", default=str(ROOT / "figures"))
  ap.add_argument("--self-test", action="store_true")
  args = ap.parse_args()
  if args.self_test:
    self_test()
    return
  if not args.run:
    ap.error("--run is required (or --self-test)")
  out = Path(args.out)
  out.mkdir(parents=True, exist_ok=True)
  runs = [load_run(Path(r)) for r in args.run]
  fig2(runs, out)
  labels = None
  lp = Path(args.labels)
  if lp.exists():
    labels = json.loads(lp.read_text())
  fig3(runs, labels, out)
  summary_table(runs, out)
  print(f"wrote {out / 'fig2_score_vs_cost.png'} and fig3_failure_breakdown.png")


if __name__ == "__main__":
  main()
