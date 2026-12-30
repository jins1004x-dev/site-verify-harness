#!/usr/bin/env python3
"""Draws the site-verify-harness architecture diagram (Figure 1 of the Writeup).

Usage: python tools/make_architecture.py [--out figures]
Writes figures/fig1_architecture.png and .svg. Pure matplotlib, no input data.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

INK = "#1f2933"
BLUE = "#1e4e79"
BLUE_FILL = "#dbe9f6"
GREEN = "#1e6b3a"
GREEN_FILL = "#dff0e3"
AMBER = "#8a5a00"
AMBER_FILL = "#fdf0d5"
GREY = "#5b6770"
GREY_FILL = "#eef1f4"
RED = "#9b2226"
RED_FILL = "#fbe7e8"


def box(ax, x, y, w, h, title, body="", fill=GREY_FILL, edge=GREY, title_size=10.5, body_size=8.3):
  patch = FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.008,rounding_size=0.02",
                         linewidth=1.4, edgecolor=edge, facecolor=fill)
  ax.add_patch(patch)
  ax.text(x + w / 2, y + h - 0.035, title, ha="center", va="top", fontsize=title_size,
          fontweight="bold", color=edge)
  if body:
    ax.text(x + w / 2, y + h - 0.085, body, ha="center", va="top", fontsize=body_size,
            color=INK, linespacing=1.28)


def arrow(ax, p1, p2, color=INK, style="-|>", width=1.6, curve=0.0, dashed=False):
  a = FancyArrowPatch(p1, p2, arrowstyle=style, mutation_scale=13, linewidth=width,
                      color=color, connectionstyle=f"arc3,rad={curve}",
                      linestyle="--" if dashed else "-", shrinkA=2, shrinkB=2)
  ax.add_patch(a)


def draw():
  fig, ax = plt.subplots(figsize=(14.2, 8.2))
  ax.set_xlim(0, 1)
  ax.set_ylim(0, 1)
  ax.axis("off")

  ax.text(0.5, 0.975, "site-verify-harness: plan, build, gate, independent critique, fix",
          ha="center", va="top", fontsize=15, fontweight="bold", color=INK)

  # --- Column 1: task container -------------------------------------------
  box(ax, 0.015, 0.36, 0.165, 0.50, "Task container\n(no network)",
      "project folder:\nPDFs, drawings, DXFs,\nXLSX, IFC, specs\n\n"
      "bash + python libs\n(pdfplumber, openpyxl,\nezdxf, ifcopenshell)\n\n"
      "MCP app servers:\ndocuments, sheets,\nemail, CAD",
      fill=GREY_FILL, edge=GREY, title_size=10, body_size=8.0)

  # --- Column 2: evaluator ------------------------------------------------
  box(ax, 0.205, 0.50, 0.105, 0.30, "Evaluator",
      "WebSocket\nprotocol v1\n\nexec / read_file\nwrite_file / http\n\n"
      "limits: 6 h,\n100M tokens,\n8 parallel req.",
      fill=GREY_FILL, edge=GREY, title_size=10, body_size=7.9)

  # --- Harness container ------------------------------------------------
  hx, hy, hw, hh = 0.34, 0.30, 0.50, 0.60
  ax.add_patch(FancyBboxPatch((hx, hy), hw, hh, boxstyle="round,pad=0.006,rounding_size=0.02",
                              linewidth=1.8, edgecolor=BLUE, facecolor="#f7fbff"))
  ax.text(hx + 0.012, hy + hh - 0.02, "serve container  ·  serve.py + harness.py  (2 CPU, 4 GB, read-only image)",
          ha="left", va="top", fontsize=10.2, fontweight="bold", color=BLUE)

  # Row A: deterministic + read-only planning
  box(ax, 0.353, 0.655, 0.115, 0.17, "1  Recon",
      "shell sweep,\nno model call\n(file types, libs,\nMCP catalog)",
      fill=GREY_FILL, edge=GREY, title_size=9.8, body_size=7.8)
  box(ax, 0.483, 0.655, 0.135, 0.17, "2  Planner",
      "read-only agent\n-> JSON deliverable\ncontract: paths,\nformats, asks, risks",
      fill=BLUE_FILL, edge=BLUE, title_size=9.8, body_size=7.8)
  box(ax, 0.633, 0.655, 0.19, 0.17, "3  Worker",
      "engineer loop: bash,\nread_file, write_file,\nmcp_search / mcp_call\n(deliverable early)",
      fill=BLUE_FILL, edge=BLUE, title_size=9.8, body_size=7.8)

  # Row B: gate, critic, fix
  box(ax, 0.353, 0.40, 0.135, 0.19, "4  Artifact gate",
      "deterministic,\n0 tokens: path,\nnon-empty, parses\n(docx/xlsx/json/py)",
      fill=GREEN_FILL, edge=GREEN, title_size=9.8, body_size=7.8)
  box(ax, 0.505, 0.40, 0.155, 0.19, "5  Critic",
      "fresh context;\nre-opens files,\nrecomputes numbers\n-> JSON gap list",
      fill=AMBER_FILL, edge=AMBER, title_size=9.8, body_size=7.8)
  box(ax, 0.678, 0.40, 0.145, 0.19, "6  Fix rounds",
      "worker resumes\nwith gaps (max 2);\ngate re-runs\nafter each round",
      fill=AMBER_FILL, edge=AMBER, title_size=9.8, body_size=7.8)

  # Row C: final + done
  box(ax, 0.505, 0.325, 0.24, 0.055, "", "", fill="#ffffff", edge="#ffffff")
  ax.text(0.625, 0.352, "7  Final summary  ->  done.final_message", ha="center", va="center",
          fontsize=9.6, fontweight="bold", color=BLUE)

  # arrows inside harness
  arrow(ax, (0.468, 0.74), (0.483, 0.74), color=GREY)
  arrow(ax, (0.618, 0.74), (0.633, 0.74), color=GREY)
  arrow(ax, (0.655, 0.655), (0.44, 0.59), color=BLUE, curve=-0.18)  # worker -> gate
  arrow(ax, (0.488, 0.49), (0.505, 0.49), color=GREEN)
  arrow(ax, (0.660, 0.49), (0.678, 0.49), color=AMBER)
  # gap loop: fix -> worker (top) and critic 'pass' -> final
  arrow(ax, (0.752, 0.59), (0.752, 0.655), color=AMBER, curve=-0.45, dashed=True)
  ax.text(0.80, 0.615, "gaps\n(<= 2 rounds)", ha="left", va="center", fontsize=8.0, color=AMBER)
  arrow(ax, (0.583, 0.40), (0.583, 0.378), color=AMBER, dashed=True)
  ax.text(0.590, 0.384, "pass", ha="left", va="center", fontsize=8.0, color=AMBER)

  # --- Column 4: model + proxy -------------------------------------------
  box(ax, 0.875, 0.62, 0.115, 0.19, "Egress proxy",
      "only host:\nmodel endpoint\n(no web search,\nno outside APIs)",
      fill="#f3f0fa", edge="#5b3fa8", title_size=9.8, body_size=7.9)
  box(ax, 0.875, 0.40, 0.115, 0.17, "Model",
      "google-cloud/\ngemini-helium\n(xhigh effort)\nkey injected by\norganisers",
      fill="#f3f0fa", edge="#5b3fa8", title_size=9.8, body_size=7.9)

  arrow(ax, (0.823, 0.74), (0.875, 0.71), color="#5b3fa8", curve=0.1)
  arrow(ax, (0.9325, 0.62), (0.9325, 0.57), color="#5b3fa8")
  ax.text(0.875, 0.822, "OpenAI-compatible chat completions\n(model calls carry reasoning_effort)",
          ha="left", va="bottom", fontsize=7.6, color="#5b3fa8")

  # --- connections: task container <-> evaluator <-> harness -------------
  arrow(ax, (0.18, 0.64), (0.205, 0.64), color=INK)
  arrow(ax, (0.205, 0.58), (0.18, 0.58), color=INK)
  arrow(ax, (0.31, 0.64), (0.34, 0.64), color=INK)
  arrow(ax, (0.34, 0.58), (0.31, 0.58), color=INK)

  # --- bottom band: the committed entry ----------------------------------
  ax.add_patch(FancyBboxPatch((0.015, 0.035), 0.975, 0.20, boxstyle="round,pad=0.004,rounding_size=0.015",
                              linewidth=1.2, edgecolor=GREY, facecolor="#fafbfc"))
  ax.text(0.028, 0.215, "Committed entry (one GitHub commit, Apache-2.0)", ha="left", va="top",
          fontsize=9.6, fontweight="bold", color=GREY)
  items = [
      ("submission.yaml", "name, model_api\n(google-cloud/*),\ninstall, serve, env"),
      ("serve.py / harness.py", "protocol entry;\n7-phase loop;\nbudgets"),
      ("taskbridge.py", "competition\nprotocol (sample,\nApache-2.0)"),
      ("artifacts/", "29 dev tasks from\neval/run.py:\nfiles + final_message"),
      ("CI: kit check", "GitHub Actions:\nvalidate, artifacts,\nkit check stages"),
  ]
  x0 = 0.03
  for title, body in items:
    box(ax, x0, 0.045, 0.175, 0.135, title, body, fill="#ffffff", edge=GREY, title_size=8.8, body_size=7.4)
    x0 += 0.19

  fig.tight_layout(pad=0.3)
  return fig


def main():
  ap = argparse.ArgumentParser()
  ap.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "figures"))
  args = ap.parse_args()
  out = Path(args.out)
  out.mkdir(parents=True, exist_ok=True)
  fig = draw()
  fig.savefig(out / "fig1_architecture.png", dpi=170, facecolor="white")
  fig.savefig(out / "fig1_architecture.svg", facecolor="white")
  print(f"wrote {out / 'fig1_architecture.png'} and .svg")


if __name__ == "__main__":
  main()
