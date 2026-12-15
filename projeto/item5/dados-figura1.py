#!/usr/bin/env python3
"""Figure 1: G against preserved fraction and relative time against hold length.

Reads versioned outputs and writes figura1-dados.tex, which figura1.tex loads
with pgfplots:

- projeto/trilha-b/trilha-b.csv, written by analisar-trilha-b.py --csv: G of
  each condition over the six interleaved runs in blocks by variant of the
  battery of 08/12 (B2), performance profile. Each point is the mean over the
  runs, and the error bar is the 95% interval of the two-stage bootstrap:
  runs resampled with replacement, then blocks of 50 rounds inside each run.
  The battery added the reversed blocks rev-5 to rev-26, f from 79.5% to
  96.2%, to the 13 conditions of item 3. Until 10/12 the figure showed the two
  runs of 06/12 (projeto/item3/intercalada.csv), with the lowest and highest
  run as the bar. Panel d uses dvr and its interval in both profiles
  (six performance runs and four default runs) for the five hold lengths.
- projeto/item3/starlink.csv: the 5th and 95th percentiles of f over the
  Starlink traces, with gaps closed at k = 1.5 RTT (Table 6 of the chapter).

The firewall with DPI band, f from 1.61% to 10.64%, comes from Table 2 of the
base paper read as 1 - f (chapter, section 7).

Usage, from the repository root:
    python -I -X utf8 projeto/item5/dados-figura1.py
"""
import csv
import os

import numpy as np

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
BATTERY = os.environ.get("BATTERY_CSV", os.path.join(ROOT, "projeto", "trilha-b", "trilha-b.csv"))
TRACES = os.path.join(ROOT, "projeto", "item3", "starlink.csv")
OUT = os.environ.get("FIGURE_DATA", os.path.join(ROOT, "figura1-dados.tex"))

PROFILE, RUNS = "performance", 6
SERIES = {
    "trocas": ["ordered", "swap-1", "swap-3", "swap-8", "swap-17", "swap-39", "rev-2"],
    "lacunas": ["ordered", "hold-1x16", "hold-2x16", "hold-4x16", "hold-8x16"],
    "blocos": ["rev-2", "rev-4", "rev-5", "rev-6", "rev-8", "rev-12", "rev-13", "rev-26"],
    "ordem": ["ordered"],
}
DPI = (1.61, 10.64)
DISTANCES = (4, 8, 16, 24, 30)
K = "1.5"


def crossing(fs, gs):
    """First f where the mean G goes from positive to zero or below, by linear
    interpolation: the rule of cruzamento() in analisar-trilha-b.py."""
    for i in range(len(fs) - 1):
        if gs[i] > 0 and gs[i + 1] <= 0:
            return fs[i] + (fs[i + 1] - fs[i]) * gs[i] / (gs[i] - gs[i + 1])
    return None


def main():
    profiles = {PROFILE: {}, "default": {}}
    with open(BATTERY, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            profiles[r["perfil"]][r["condicao"]] = r
    rows = profiles[PROFILE]
    used = {c for conds in SERIES.values() for c in conds}
    missing = sorted(used - set(rows))
    if missing:
        raise SystemExit("conditions missing from %s: %s" % (BATTERY, missing))
    runs = {int(rows[c]["execucoes"]) for c in used}
    if runs != {RUNS}:
        raise SystemExit("expected %d runs per condition, found %s" % (RUNS, sorted(runs)))
    with open(TRACES, newline="", encoding="utf-8") as fh:
        f_traces = [float(r["f_k" + K]) for r in csv.DictReader(fh)]
    p5, p95 = np.percentile(f_traces, [5, 95])

    out = ["% Written by dados-figura1.py from projeto/trilha-b/trilha-b.csv",
           "%% (B2, 08/12, both profiles) and projeto/item3/starlink.csv"
           " (k = %s). Do not edit." % K,
           "% Columns: f; mean G; 95% interval of the two-stage bootstrap; g."]
    for name, conds in SERIES.items():
        out.append("\\pgfplotstableread{")
        out.append("f G lo hi g")
        for c in conds:
            r = rows[c]
            out.append("%.4f %.4f %.4f %.4f %.1f" % tuple(
                float(r[k]) for k in ("f", "G", "G_lo", "G_hi", "g")))
        out.append("}\\fig%s" % name)
    for profile, count in ((PROFILE, RUNS), ("default", 4)):
        out.extend(["\\pgfplotstableread{", "d dvr lo hi"])
        for d in DISTANCES:
            r = profiles[profile]["hold-4x%d" % d]
            if int(r["execucoes"]) != count or abs(float(r["f"]) - 800/156) > 1e-5:
                raise ValueError("unexpected hold data: %s, d=%d" % (profile, d))
            out.append("%d %.4f %.4f %.4f" % (d, float(r["dvr"]),
                                               float(r["dvr_lo"]), float(r["dvr_hi"])))
        out.append("}\\fig%s" % profile)
    out.append("\\def\\figdpilo{%g}\\def\\figdpihi{%g}" % DPI)
    out.append("\\def\\figstarlo{%.4f}\\def\\figstarhi{%.4f}" % (p5, p95))
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(out) + "\n")

    blocks = SERIES["blocos"]
    fstar = crossing([float(rows[c]["f"]) for c in blocks],
                     [float(rows[c]["G"]) for c in blocks])
    print("%s: %d traces, f p5 %.3f%% e p95 %.2f%%; G em ordem %.1f%%; "
          "curva média dos blocos cruza o zero em f = %s"
          % (os.path.relpath(OUT, ROOT), len(f_traces), p5, p95,
             float(rows["ordered"]["G"]),
             "%.1f%%" % fstar if fstar is not None else "nenhum ponto"))


if __name__ == "__main__":
    main()
