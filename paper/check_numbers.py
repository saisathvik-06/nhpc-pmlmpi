#!/usr/bin/env python3
"""Check that every number in paper/main.tex is traceable to the analysis outputs
(CLAUDE.md rule 1: no invented numbers).

paper/NUMBERS.tsv has one row per claim:
  paper_text  an exact substring of main.tex that contains the number(s)
  sources     one or more  path::snippet  pairs joined by " && "; each snippet must occur
              in that file (runs of spaces in the snippet match any whitespace)
  note        how the number follows from the source (rounding, difference, ...)

The script checks
  1. every paper_text occurs in main.tex;
  2. every snippet occurs in its source file;
  3. every number in the paper body (abstract to acknowledgment, TikZ code excluded) is
     covered by some paper_text, unless it is a design constant, label or version listed
     below.
Exit status 0 only if all three pass.

Run:  py paper/check_numbers.py
"""
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEX = ROOT / "paper" / "main.tex"
MAP = ROOT / "paper" / "NUMBERS.tsv"

# Strings removed before scanning for numbers: versions, names and labels, not results.
NOT_DATA_STRINGS = [
    "Open MPI 2.1.1", "OSU Micro-Benchmarks 7.5.3", "Claude Opus 5.5", "E5-2630 v4",
    "log$_2$", "70/30", "BT2024209", "3rd-year",
]
# Small integers that are grid values, counts of things we chose, or labels:
# nodes 1/2/4/8, PPN 2-16, 21 sizes, 3/5 repeats, 10 seeds/iterations, 6/5 algorithms,
# the 10% threshold, Q1-Q3, Fig. 1/2, future-work items (1)-(5).
SMALL_INTS = {"1", "2", "3", "4", "5", "6", "8", "10", "16", "21"}
NUM = re.compile(r"(?<![\w.])\d+(?:,\d{3})*(?:\.\d+)?(?!\w)")


def flex(snippet):
    return re.compile(re.escape(snippet.strip()).replace(r"\ ", r"\s+"))


def body_text(tex):
    a = tex.index(r"\begin{abstract}")
    b = tex.index(r"\begin{thebibliography}")
    body = re.sub(r"\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}", " ", tex[a:b], flags=re.S)
    body = "\n".join(l.split("%")[0] if not l.lstrip().startswith("%") else ""
                     for l in body.replace(r"\%", " PCT").splitlines())
    for s in NOT_DATA_STRINGS:
        body = body.replace(s, " ")
    return body


def main():
    tex = TEX.read_text(encoding="utf-8")
    rows = list(csv.DictReader(MAP.open(encoding="utf-8"), delimiter="\t"))
    bad = 0
    cache = {}
    for i, r in enumerate(rows, start=2):
        if r["paper_text"] not in tex:
            print("line %d: paper_text not in main.tex: %r" % (i, r["paper_text"]))
            bad += 1
        for src in r["sources"].split(" && "):
            path, _, snip = src.partition("::")
            f = ROOT / path.strip()
            if not f.exists():
                print("line %d: missing source file %s" % (i, path))
                bad += 1
                continue
            text = cache.setdefault(f, f.read_text(encoding="utf-8", errors="replace"))
            if not flex(snip).search(text):
                print("line %d: snippet not found in %s: %r" % (i, path, snip))
                bad += 1
    covered = set()
    for r in rows:
        covered |= set(NUM.findall(r["paper_text"].replace(r"\%", " PCT")))
    tokens = NUM.findall(body_text(tex))
    missing = sorted({t for t in tokens if t not in SMALL_INTS and t not in covered},
                     key=lambda t: float(t.replace(",", "")))
    for t in missing:
        print("number in paper without a NUMBERS.tsv row: %s" % t)
    print("%d rows, %d numbers in the paper body (%d distinct), %d snippet/text problems, "
          "%d untraced numbers" % (len(rows), len(tokens), len(set(tokens)), bad, len(missing)))
    ok = bad == 0 and not missing
    print("RESULT:", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
