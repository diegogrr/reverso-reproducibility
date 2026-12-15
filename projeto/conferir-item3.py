#!/usr/bin/env python3
"""Robustness checks of item 3, raised by the methodological review of 07/12/2026.

Reads the per-flight samples of the interleaved runs and the Criterion series
summary, and prints, run by run:

  1. machine state by tenth of the run: the median round of each tenth over
     the run's median round (1.00 is a typical round); tenths above FLAG are
     flagged;
  2. G by three estimators: ratio of medians (the chapter's), ratio of means
     and median of the per-round paired ratios;
  3. G after dropping the flagged tenths;
  4. the predecessor effect: a flight preceded by a flight of the other variant
     against one preceded by the same variant, per condition;
  5. f*, where G crosses zero, by the straight line through rev-4 and rev-13;
  6. VReverso cost models on the per-condition medians;
  7. residuals of the two-term model per condition, and fits by family: swaps
     alone, inverted blocks alone, and the marginal cost per preserved frame
     between consecutive conditions of the swap and inverted-block line.

Usage:
  python -I projeto/conferir-item3.py --contagens projeto/item3/intercalada.csv \
      --serie projeto/item3/serie.csv resultados/quic_item3_*_interleaved-*
"""
import argparse
import csv
import os
import sys

import numpy as np

DISCARD = 100   # warm-up rounds left out, as in analisar-item3.py
FLAG = 1.05     # a tenth whose median round is 5% slower than typical
SHOW = ["ordered", "swap-17", "rev-2", "hold-8x16", "rev-4", "rev-13"]
SWAP_REV = ["swap-1", "swap-3", "swap-8", "swap-17", "swap-39", "rev-2", "rev-4", "rev-13"]
HOLDS = ["hold-1x16", "hold-2x16", "hold-4x16", "hold-8x16"]


def br(x, nd=1):
    return ("%.*f" % (nd, x)).replace(".", ",")


def counts(path):
    """Validation counts per condition: (above-gap arrivals, preserved, f %)."""
    out = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            out[r["condicao"]] = (int(r["chegadas_acima"]), int(r["preservados"]), float(r["f"]))
    return out


def load(run):
    """Per-flight times (us) by (variant, condition), indexed by round, and the
    flights in time order."""
    rows = []
    with open(os.path.join(run, "amostras.csv"), newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append((int(r["rodada"]), int(r["posicao"]), int(r["repeticao"]),
                         r["condicao"], r["variante"], int(r["ns"]) / 1e3))
    rows.sort()
    nrounds = rows[-1][0] + 1
    t = {}
    for rd, _, _, c, v, us in rows:
        t.setdefault((v, c), np.full(nrounds, np.nan))[rd] = us
    return rows, t, nrounds


def gain(v1, vr):
    return 100 * (np.median(v1) / np.median(vr) - 1)


def tenths(t, nrounds):
    """Median round time per tenth, relative to the run's typical round.

    A round's time is the mean, over its flights, of each flight's time over
    the median of its (variant, condition). The mean of such ratios sits above
    1 because the times are skewed to the right, so each tenth is compared
    with the median round of the kept rounds, not with 1."""
    keys = sorted(t)
    norm = np.vstack([t[k] / np.nanmedian(t[k][DISCARD:]) for k in keys])
    per_round = norm.mean(axis=0)
    typical = np.median(per_round[DISCARD:])
    step = nrounds // 10
    med = []
    for i in range(10):
        lo = max(i * step, DISCARD)
        med.append(float(np.median(per_round[lo:(i + 1) * step]) / typical))
    return med, step


def predecessor(rows, conds):
    """Median of flights preceded by the other variant over those preceded by
    the same variant, minus one, per variant and condition."""
    groups = {}
    prev = None
    for rd, _, _, c, v, us in rows:
        if rd >= DISCARD and prev is not None:
            groups.setdefault((v, c, prev == v), []).append(us)
        prev = v
    out = {}
    for v in ("VReverso", "v1"):
        eff = []
        for c in conds:
            same, other = groups.get((v, c, True), []), groups.get((v, c, False), [])
            if len(same) >= 50 and len(other) >= 50:
                eff.append(100 * (np.median(other) / np.median(same) - 1))
        out[v] = eff
    return out


def crossing(g4, g13, f4, f13):
    """f where the straight line through (f4, g4) and (f13, g13) crosses zero."""
    if g4 == g13:
        return float("nan")
    return f4 + g4 / (g4 - g13) * (f13 - f4)


def lstsq(X, y):
    coef = np.linalg.lstsq(X, y, rcond=None)[0]
    return coef, y - X @ coef


def models(tvr, cnt, conds):
    """Cost models of the VReverso median time per condition (us)."""
    y = np.array([tvr[c] for c in conds])
    n = np.array([cnt[c][1] for c in conds], float)
    above = np.array([cnt[c][0] - cnt[c][1] for c in conds], float)
    disorder = np.array([c != "ordered" for c in conds], float)
    one = np.ones_like(n)
    lines = []
    X1 = np.column_stack([one, n])
    c1, r1 = lstsq(X1, y)
    hat1 = np.diag(X1 @ np.linalg.pinv(X1.T @ X1) @ X1.T)
    lev = ", ".join("%s %s" % (c, br(h, 2)) for c, h in zip(conds, hat1) if h > 0.2)
    lines.append("1 termo: %s ns/preservado; resíduo máx. %s µs; alavancagem > 0,2: %s"
                 % (br(1e3 * c1[1], 0), br(np.abs(r1).max(), 1), lev))
    X2 = np.column_stack([one, n, above])
    c2, r2 = lstsq(X2, y)
    hat2 = np.diag(X2 @ np.linalg.pinv(X2.T @ X2) @ X2.T)
    worst = conds[int(np.argmax(np.abs(r2)))]
    lines.append("2 termos: %s ns/preservado, %s ns/chegada sem cópia; resíduo máx. %s µs (%s); "
                 "alavancagem de hold-8x16 %s"
                 % (br(1e3 * c2[1], 0), br(1e3 * c2[2], 0), br(np.abs(r2).max(), 1), worst,
                    br(hat2[conds.index("hold-8x16")], 2)))
    X3 = np.column_stack([one, disorder, n, above])
    c3, r3 = lstsq(X3, y)
    lines.append("2 termos e indicador de desordem: indicador %s µs, %s ns/preservado, "
                 "%s ns/chegada sem cópia; resíduo máx. %s µs"
                 % (br(c3[1], 2), br(1e3 * c3[2], 0), br(1e3 * c3[3], 0), br(np.abs(r3).max(), 1)))
    # Holds only: one event = 2 preserved frames + 14 arrivals above the gap.
    m = np.array([int(c.split("-")[1].split("x")[0]) for c in HOLDS], float)
    ch, _ = lstsq(np.column_stack([np.ones_like(m), m]), np.array([tvr[c] for c in HOLDS]))
    lines.append("só retenções: %s µs por lacuna (2 preservados e 14 chegadas sem cópia)"
                 % br(ch[1], 2))
    # The chapter's line through swaps and block reversals, and the excess of
    # 1 to 17 swaps over it (section 6, second paragraph).
    xs = np.array([cnt[c][1] for c in SWAP_REV], float)
    cs, _ = lstsq(np.column_stack([np.ones_like(xs), xs]), np.array([tvr[c] for c in SWAP_REV]))
    t0 = tvr["ordered"]
    excess = [tvr[c] - t0 - cs[1] * cnt[c][1] for c in ("swap-1", "swap-3", "swap-8", "swap-17")]
    lines.append("reta de trocas e blocos: %s ns/preservado; excesso de swap-1 a swap-17 de %s a %s µs"
                 % (br(1e3 * cs[1], 0), br(min(excess), 1), br(max(excess), 1)))
    return lines


def diagnostics(tvr, cnt, conds):
    """Residuals of the two-term fit and fits by family (us and ns)."""
    y = np.array([tvr[c] for c in conds])
    n = np.array([cnt[c][1] for c in conds], float)
    above = np.array([cnt[c][0] - cnt[c][1] for c in conds], float)
    _, res = lstsq(np.column_stack([np.ones_like(n), n, above]), y)
    lines = ["resíduos de 2 termos (µs, medido menos ajustado): "
             + "; ".join("%s %s" % (c, br(r, 1)) for c, r in zip(conds, res))]
    t0 = tvr["ordered"]
    fams = []
    for name, family in (("só trocas", [c for c in SWAP_REV if c.startswith("swap")]),
                         ("só blocos invertidos", [c for c in SWAP_REV if c.startswith("rev")])):
        x = np.array([cnt[c][1] for c in family], float)
        coef, _ = lstsq(np.column_stack([np.ones_like(x), x]), np.array([tvr[c] for c in family]))
        fams.append("%s %s ns/preservado, intercepto %s µs acima de ordered"
                    % (name, br(1e3 * coef[1], 0), br(coef[0] - t0, 1)))
    lines.append("ajustes por família: " + "; ".join(fams))
    line = ["swap-17", "swap-39", "rev-2", "rev-4", "rev-13"]
    steps = ["%s→%s %s" % (a, b, br(1e3 * (tvr[b] - tvr[a]) / (cnt[b][1] - cnt[a][1]), 0))
             for a, b in zip(line, line[1:])]
    lines.append("custo marginal por quadro preservado (ns): " + "; ".join(steps)
                 + "; ordered→swap-1 %s µs" % br(tvr["swap-1"] - t0, 1))
    return lines


def series_crossings(path, cnt):
    """f* per Criterion run, from the series summary."""
    g = {}
    with open(path, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            g.setdefault((r["perfil"], r["primeira"], r["rodada"]), {})[r["condicao"]] = float(r["G"])
    out = []
    for (perfil, first, run), x in sorted(g.items()):
        if "rev-4" in x and "rev-13" in x:
            fs = crossing(x["rev-4"], x["rev-13"], cnt["rev-4"][2], cnt["rev-13"][2])
            out.append("Criterion, %s, %s primeiro: G(rev-4) %s, G(rev-13) %s, f* %s%%"
                       % (perfil, "v1" if first == "v1" else "VReverso", br(x["rev-4"]),
                          br(x["rev-13"]), br(fs)))
    return out


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("runs", nargs="+", help="result folders of the interleaved runs")
    ap.add_argument("--contagens", required=True, help="intercalada.csv, for the validation counts")
    ap.add_argument("--serie", help="serie.csv, for the Criterion crossings")
    args = ap.parse_args()
    cnt = counts(args.contagens)
    conds = list(cnt)
    for run in args.runs:
        rows, t, nrounds = load(run)
        env = {}
        with open(os.path.join(run, "ambiente.txt"), encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if ":" in line:
                    k, v = line.split(":", 1)
                    env[k.strip()] = v.strip()
        kept = slice(DISCARD, nrounds)
        print("\n== %s (agrupamento %s, %d rodadas, %d descartadas)"
              % (os.path.basename(run), env.get("agrupamento", "?"), nrounds, DISCARD))
        med, step = tenths(t, nrounds)
        flagged = [i for i, m in enumerate(med) if m > FLAG]
        print("  décimos, rodada típica = 1,00: %s; acima de %s: %s"
              % (" ".join(br(m, 2) for m in med), br(FLAG, 2),
                 ", ".join("%dº (rodadas %d-%d)" % (i + 1, i * step, (i + 1) * step - 1)
                           for i in flagged) or "nenhum"))
        keep = np.ones(nrounds, bool)
        keep[:DISCARD] = False
        for i in flagged:
            keep[i * step:(i + 1) * step] = False
        g_rm, g_mean, g_pair, g_drop, tvr = {}, {}, {}, {}, {}
        for c in conds:
            a, b = t[("v1", c)][kept], t[("VReverso", c)][kept]
            g_rm[c] = gain(a, b)
            g_mean[c] = 100 * (np.mean(a) / np.mean(b) - 1)
            g_pair[c] = 100 * (np.median(a / b) - 1)
            g_drop[c] = gain(t[("v1", c)][keep], t[("VReverso", c)][keep])
            tvr[c] = float(np.median(b))
        print("  G pela razão das medianas / razão das médias / mediana das razões pareadas:")
        print("    " + "; ".join("%s %s / %s / %s" % (c, br(g_rm[c]), br(g_mean[c]), br(g_pair[c]))
                                 for c in SHOW))
        dev = max(max(abs(g_mean[c] - g_rm[c]), abs(g_pair[c] - g_rm[c])) for c in conds)
        print("    maior diferença entre estimadores nas 13 condições: %s pontos" % br(dev))
        if flagged:
            d = max(abs(g_drop[c] - g_rm[c]) for c in conds)
            print("  sem os décimos marcados: maior mudança de G nas 13 condições: %s pontos; %s"
                  % (br(d), "; ".join("%s %s" % (c, br(g_drop[c])) for c in SHOW)))
        pred = predecessor(rows, conds)
        for v in ("VReverso", "v1"):
            e = pred[v]
            if e:
                print("  %s precedido pela outra variante, contra a mesma: mediana %s%%, de %s%% a %s%% "
                      "(%d condições)" % (v, br(np.median(e)), br(min(e)), br(max(e)), len(e)))
        fs = crossing(g_rm["rev-4"], g_rm["rev-13"], cnt["rev-4"][2], cnt["rev-13"][2])
        print("  G(rev-4) %s, G(rev-13) %s, f* %s%%" % (br(g_rm["rev-4"]), br(g_rm["rev-13"]), br(fs)))
        for line in models(tvr, cnt, conds) + diagnostics(tvr, cnt, conds):
            print("  " + line)
    if args.serie:
        print()
        for line in series_crossings(args.serie, cnt):
            print(line)


if __name__ == "__main__":
    main()
