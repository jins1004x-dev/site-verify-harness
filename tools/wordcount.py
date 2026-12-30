#!/usr/bin/env python3
"""Counts the words of the Writeup the way Kaggle does: whitespace-separated
tokens over the visible text (HTML comments removed). Fails with exit 1 when
over the 2,000-word limit.

Usage: python tools/wordcount.py writeup_draft.md
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LIMIT = 2000


def main():
  path = Path(sys.argv[1] if len(sys.argv) > 1 else "writeup_draft.md")
  text = path.read_text(encoding="utf-8")
  text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
  # table pipes and markdown emphasis are not words
  text = re.sub(r"[|#*_`>]", " ", text)
  words = [w for w in text.split() if re.search(r"[A-Za-z0-9가-힣]", w)]
  count = len(words)
  placeholders = len(re.findall(r"⟨[^⟩]*⟩", text))
  print(f"{path}: {count} words (limit {LIMIT}); {placeholders} placeholders still to fill")
  sys.exit(0 if count <= LIMIT else 1)


if __name__ == "__main__":
  main()
