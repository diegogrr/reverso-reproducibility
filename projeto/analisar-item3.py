#!/usr/bin/env python3
"""Analysis of the item 3 series (suite quic_item3, mode series).

For every run directory given, reads the functional counts printed before
timing (PILOT lines in bench.log) and the Criterion samples of each
condition, and reports per condition:

  g  share of VReverso data datagrams that arrived above a gap
  f  share whose payload VReverso saved and later restored (the copies)
  G  = 100 * (t_v1 / t_VReverso - 1): processing throughput gain on the same
     bytes, from the medians of CPU time per flight, with a 95% interval from
     a block bootstrap of consecutive samples, each variant resampled apart
  dVR, dv1  CPU time of each variant relative to the in-order condition of
     the same run, in percent

A least-squares line of each variant's time on the number of preserved
frames gives, per run, the cost of one preserved frame and the f at which the
lines cross, G = 0 (an extrapolation when it falls beyond the measured f).

The warm-up point opens each run and is left out. Runs of the same profile
are then combined: mean G and the spread between runs, which, when the runs
measured the variants in opposite orders, bounds the effect of that order.

Two kinds of run are read. Criterion runs (mode series) keep one sample.json
per condition and variant. Interleaved runs (mode interleaved) keep
amostras.csv, one line per flight, every round timing each condition with
both variants in a shuffled order; their first DISCARD rounds are left out as
warm-up, and the bootstrap resamples blocks of whole rounds, so that the
intervals of G and of the costs relative to the in-order condition keep the
pairing between conditions measured side by side.

Usage: python -I analisar-item3.py [--csv out.csv] <run dir> [...]
"""
import argparse
import csv
import json
import os
import re
import sys

import numpy as np

GROUP = "Item3_Recv_path"
V1 = "Quic_V1_Recv_path"
V3 = "Quic_V3_Recv_Path"
BLOCK = 50      # consecutive samples (or rounds) per bootstrap block
REPS = 2000     # bootstrap replicates
SEED = 20261206
DISCARD = 100   # first rounds of an interleaved run, left out as warm-up


def read_env(run):
    env = {}
    with open(os.path.join(run, "ambiente.txt"), encoding="utf-8",
              errors="replace") as fh:
        for line in fh:
            key, sep, value = line.strip().partition(": ")
            if sep:
                env.setdefault(key.strip(), value.strip())
    return env


def read_pilot(run):
    """{(protocol, condition): {field: value}} from the PILOT lines."""
    counts = {}
    with open(os.path.join(run, "bench.log"), encoding="utf-8",
              errors="replace") as fh:
        for line in fh:
            if not line.startswith("PILOT "):
                continue
            fields = dict(kv.split("=", 1) for kv in line.split()[1:])
            counts[(fields["protocol"], fields["condition"])] = fields
    return counts


def samples(run, variant, cond):
    path = os.path.join(run, "criterion", GROUP, variant, cond, "new",
                        "sample.json")
    with open(path) as fh:
        s = json.load(fh)
    return np.asarray(s["times"]) / np.asarray(s["iters"])


def boot_medians(x, rng):
    n = len(x) // BLOCK * BLOCK
    blocks = x[:n].reshape(-1, BLOCK)
    pick = rng.integers(0, len(blocks), size=(REPS, len(blocks)))
    return np.median(blocks[pick].reshape(REPS, -1), axis=1)


def drift(x):
    """Median of the last tenth of the samples over the first, minus 1."""
    k = len(x) // 10
    return np.median(x[-k:]) / np.median(x[:k]) - 1


def conditions(env, counts):
    listed = env.get("condicoes", "")
    if "), " in listed:
        listed = listed.split("), ", 1)[1]
    if listed and "(" not in listed and " " not in listed:
        return [c for c in listed.split(",") if c]
    seen = []
    for (_, cond) in counts:
        if cond not in seen:
            seen.append(cond)
    return seen


def read_rounds(run):
    """{(repetition, variant dir, condition): ns per kept round}."""
    raw = {}
    with open(os.path.join(run, "amostras.csv"), newline="") as fh:
        for r in csv.DictReader(fh):
            key = (int(r.get("repeticao") or 0),
                   V1 if r["variante"] == "v1" else V3, r["condicao"])
            raw.setdefault(key, []).append((int(r["rodada"]), float(r["ns"])))
    out = {}
    for key, pairs in raw.items():
        pairs.sort()
        rounds = [p[0] for p in pairs]
        assert rounds == list(range(len(rounds))), key
        out[key] = np.array([p[1] for p in pairs[DISCARD:]])
    return out


def counts_row(env, run, cond, counts, method):
    vr = counts[("VReverso", cond)]
    assert vr["verified_bytes"] == vr["size"], cond
    assert counts[("v1", cond)]["verified_bytes"] == vr["size"], cond
    assert vr["saved"] == vr["model_saved"] == vr["restored"], cond
    packets = int(vr["packets"])
    first = (env.get("primeira_variante") if method == "criterion"
             else "sorteio, semente %s" % env.get("semente", "?"))
    return {
        "metodo": method,
        "perfil": env["perfil"].split()[0],
        "rodada": os.path.basename(os.path.normpath(run)),
        "primeira": first,
        "condicao": cond,
        "pacotes_vr": packets,
        "chegadas_acima": int(vr["gap"]),
        "preservados": int(vr["saved"]),
        "g": 100 * int(vr["gap"]) / packets,
        "f": 100 * int(vr["saved"]) / packets,
    }


def analyse(run, rng):
    env = read_env(run)
    counts = read_pilot(run)
    if env.get("exit_status") != "0":
        sys.exit("%s: exit_status %s" % (run, env.get("exit_status")))
    if os.path.exists(os.path.join(run, "amostras.csv")):
        return env, analyse_interleaved(run, env, counts, rng)
    rows = []
    for cond in conditions(env, counts):
        row = counts_row(env, run, cond, counts, "criterion")
        for k in ("custo_ns_lo", "custo_ns_hi", "custo2_preservado_ns",
                  "custo2_preservado_lo", "custo2_preservado_hi",
                  "custo2_acima_ns", "custo2_acima_lo", "custo2_acima_hi"):
            row[k] = float("nan")
        x1, x3 = samples(run, V1, cond), samples(run, V3, cond)
        m1, m3 = np.median(x1), np.median(x3)
        reps = 100 * (boot_medians(x1, rng) / boot_medians(x3, rng) - 1)
        row.update({
            "t_v1_us": m1 / 1e3,
            "t_vr_us": m3 / 1e3,
            "G": 100 * (m1 / m3 - 1),
            "G_lo": np.percentile(reps, 2.5),
            "G_hi": np.percentile(reps, 97.5),
            "deriva_v1": 100 * drift(x1),
            "deriva_vr": 100 * drift(x3),
        })
        rows.append(row)
    base = next((r for r in rows if r["condicao"] == "ordered"), None)
    for r in rows:
        r["dvr"] = 100 * (r["t_vr_us"] / base["t_vr_us"] - 1) if base else float("nan")
        r["dv1"] = 100 * (r["t_v1_us"] / base["t_v1_us"] - 1) if base else float("nan")
        for k in ("dvr_lo", "dvr_hi", "dv1_lo", "dv1_hi"):
            r[k] = float("nan")
    return env, rows


def analyse_interleaved(run, env, counts, rng):
    """Rows for the first and the last flight of each drawn slot.

    The first flight of a slot follows other conditions and variants (cold
    regime); the last follows flights of its own (hot regime, as in
    Criterion). With a single flight per slot there is one regime.
    """
    every = read_rounds(run)
    present = sorted({k[0] for k in every})
    regimes = [present[0]] + present[1:][-1:]
    rows = []
    # Runs before ITEM3_GROUP existed drew every slot together.
    group = env.get("agrupamento", "misto")
    for rep in regimes:
        x = {(v, c): a for (r, v, c), a in every.items() if r == rep}
        name = ("intercalado, %s" % group if len(regimes) == 1
                else "intercalado, %s, %da execução" % (group, rep + 1))
        rows += interleaved_rows(run, env, counts, rng, x, name)
    return rows


def interleaved_rows(run, env, counts, rng, x, name):
    kept = {len(v) for v in x.values()}
    assert len(kept) == 1, kept
    nb = kept.pop() // BLOCK
    pick = rng.integers(0, nb, size=(REPS, nb))
    idx = (pick[:, :, None] * BLOCK + np.arange(BLOCK)).reshape(REPS, -1)
    med = {k: np.median(v) for k, v in x.items()}
    boot = {k: np.median(v[idx], axis=1) for k, v in x.items()}
    ci = lambda reps: (np.percentile(reps, 2.5), np.percentile(reps, 97.5))
    rows = []
    for cond in conditions(env, counts):
        row = counts_row(env, run, cond, counts, name)
        k1, k3 = (V1, cond), (V3, cond)
        b1, b3 = (V1, "ordered"), (V3, "ordered")
        G_lo, G_hi = ci(100 * (boot[k1] / boot[k3] - 1))
        dvr_lo, dvr_hi = ci(100 * (boot[k3] / boot[b3] - 1))
        dv1_lo, dv1_hi = ci(100 * (boot[k1] / boot[b1] - 1))
        row.update({
            "t_v1_us": med[k1] / 1e3,
            "t_vr_us": med[k3] / 1e3,
            "G": 100 * (med[k1] / med[k3] - 1),
            "G_lo": G_lo,
            "G_hi": G_hi,
            "deriva_v1": 100 * drift(x[k1]),
            "deriva_vr": 100 * drift(x[k3]),
            "dvr": 100 * (med[k3] / med[b3] - 1),
            "dv1": 100 * (med[k1] / med[b1] - 1),
            "dvr_lo": dvr_lo,
            "dvr_hi": dvr_hi,
            "dv1_lo": dv1_lo,
            "dv1_hi": dv1_hi,
        })
        rows.append(row)
    # Cost of one preserved frame: slope of the VReverso medians on the
    # preserved frames, with its interval from the same round blocks.
    n = np.array([r["preservados"] for r in rows], float)
    m = np.array([boot[(V3, r["condicao"])] for r in rows]) / 1e3
    nc = n - n.mean()
    slopes = (nc[:, None] * (m - m.mean(axis=0))).sum(axis=0) / (nc ** 2).sum()
    lo, hi = ci(1e3 * slopes)
    for r in rows:
        r["custo_ns_lo"], r["custo_ns_hi"] = lo, hi
    # Two kinds of cost, told apart by the holds: each preserved frame, and
    # each arrival above a gap decrypted in place, without a copy.
    above = np.array([r["chegadas_acima"] - r["preservados"] for r in rows], float)
    X = np.column_stack([np.ones_like(n), n, above])
    point = np.linalg.lstsq(X, np.array([r["t_vr_us"] for r in rows]), rcond=None)[0]
    coefs = np.linalg.lstsq(X, m, rcond=None)[0]
    p_lo, p_hi = ci(1e3 * coefs[1])
    a_lo, a_hi = ci(1e3 * coefs[2])
    for r in rows:
        r.update({
            "custo2_preservado_ns": 1e3 * point[1],
            "custo2_preservado_lo": p_lo,
            "custo2_preservado_hi": p_hi,
            "custo2_acima_ns": 1e3 * point[2],
            "custo2_acima_lo": a_lo,
            "custo2_acima_hi": a_hi,
        })
    return rows


def br(v, nd=1):
    return ("%.*f" % (nd, v)).replace(".", ",")


def print_run(run, env, rows):
    print("\n## %s" % os.path.basename(os.path.normpath(run)))
    print("\n%s; perfil %s; primeira variante %s; imagem %s; CPU ociosa antes: %s%%"
          % (env.get("model name", "?"), env["perfil"],
             rows[0]["primeira"], env.get("imagem", "?")[:19],
             env.get("cpu_ociosa_antes_pct", "?")))
    print("\nMétodo: %s." % rows[0]["metodo"])
    print("\n| Condição | g (%) | f (%) | v1 (µs) | VReverso (µs) | G (%) | IC 95% | ΔVReverso (%) | Δv1 (%) |")
    print("|---|---:|---:|---:|---:|---:|---|---:|---:|")
    for r in rows:
        dvr, dv1 = br(r["dvr"]), br(r["dv1"])
        if not np.isnan(r["dvr_lo"]):
            dvr += " (%s a %s)" % (br(r["dvr_lo"]), br(r["dvr_hi"]))
            dv1 += " (%s a %s)" % (br(r["dv1_lo"]), br(r["dv1_hi"]))
        print("| `%s` | %s | %s | %s | %s | %s | %s a %s | %s | %s |"
              % (r["condicao"], br(r["g"]), br(r["f"]), br(r["t_v1_us"], 2),
                 br(r["t_vr_us"], 2), br(r["G"]), br(r["G_lo"]), br(r["G_hi"]),
                 dvr, dv1))
    worst = max(rows, key=lambda r: max(abs(r["deriva_v1"]), abs(r["deriva_vr"])))
    print("\nMaior deriva (mediana do último décimo das amostras sobre o primeiro): "
          "`%s`, v1 %s%%, VReverso %s%%."
          % (worst["condicao"], br(worst["deriva_v1"]), br(worst["deriva_vr"])))


def fit_cost(rows):
    """Least squares of each variant's time on the preserved frames.

    Returns (a_vr, b_vr, r2_vr, a_v1, b_v1, n_star): intercepts in µs, slopes
    in µs per preserved frame, R² of the VReverso fit and the number of
    preserved frames at which the two fitted lines cross (G = 0), None when
    they do not cross ahead.
    """
    n = np.array([r["preservados"] for r in rows], float)
    t3 = np.array([r["t_vr_us"] for r in rows])
    t1 = np.array([r["t_v1_us"] for r in rows])
    b3, a3 = np.polyfit(n, t3, 1)
    b1, a1 = np.polyfit(n, t1, 1)
    r2 = 1 - np.sum((t3 - (a3 + b3 * n)) ** 2) / np.sum((t3 - t3.mean()) ** 2)
    n_star = (a1 - a3) / (b3 - b1) if b3 > b1 else None
    return a3, b3, r2, a1, b1, n_star


def print_fit(run, rows):
    a3, b3, r2, a1, b1, n_star = fit_cost(rows)
    packets = rows[0]["pacotes_vr"]
    cross = ("G = 0 em %s quadros preservados, f* = %s%%"
             % (br(n_star, 0), br(100 * n_star / packets))
             if n_star is not None else "as retas não se cruzam")
    interval = ""
    if not np.isnan(rows[0]["custo_ns_lo"]):
        interval = " (IC 95%% %s a %s)" % (br(rows[0]["custo_ns_lo"], 0),
                                          br(rows[0]["custo_ns_hi"], 0))
    print("\nAjuste linear sobre os quadros preservados: VReverso %s µs + %s ns "
          "por quadro%s (R² = %s); v1 %s µs + %s ns por quadro; %s."
          % (br(a3, 2), br(1e3 * b3, 0), interval, br(r2, 3), br(a1, 2),
             br(1e3 * b1, 0), cross))
    r = rows[0]
    if not np.isnan(r["custo2_preservado_ns"]):
        print("Ajuste com dois termos, VReverso: %s ns por quadro preservado "
              "(IC 95%% %s a %s) e %s ns por chegada acima da lacuna sem cópia "
              "(IC 95%% %s a %s)."
              % (br(r["custo2_preservado_ns"], 0), br(r["custo2_preservado_lo"], 0),
                 br(r["custo2_preservado_hi"], 0), br(r["custo2_acima_ns"], 0),
                 br(r["custo2_acima_lo"], 0), br(r["custo2_acima_hi"], 0)))


def print_combined(rows):
    by_profile = {}
    for r in rows:
        key = (r["metodo"], r["perfil"])
        by_profile.setdefault(key, {}).setdefault(r["condicao"], []).append(r)
    for (method, profile), conds in by_profile.items():
        runs = sorted({r["rodada"] for rs in conds.values() for r in rs})
        if len(runs) < 2:
            continue
        print("\n## Perfil %s, método %s, %d rodadas combinadas"
              % (profile, method, len(runs)))
        print("\n| Condição | g (%) | f (%) | G médio (%) | G por rodada (%) | Amplitude (p.p.) |")
        print("|---|---:|---:|---:|---|---:|")
        for cond, rs in conds.items():
            assert len({(r["g"], r["f"]) for r in rs}) == 1, cond
            gs = [r["G"] for r in rs]
            per_run = "; ".join("%s (%s primeiro)" % (br(r["G"]), r["primeira"]) for r in rs)
            print("| `%s` | %s | %s | %s | %s | %s |"
                  % (cond, br(rs[0]["g"]), br(rs[0]["f"]), br(np.mean(gs)),
                     per_run, br(max(gs) - min(gs))))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", help="write every row to this CSV file")
    ap.add_argument("runs", nargs="+")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    rng = np.random.default_rng(SEED)
    all_rows = []
    for run in args.runs:
        env, rows = analyse(run, rng)
        for method in dict.fromkeys(r["metodo"] for r in rows):
            part = [r for r in rows if r["metodo"] == method]
            print_run(run, env, part)
            print_fit(run, part)
        all_rows.extend(rows)
    print_combined(all_rows)
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(all_rows[0]))
            w.writeheader()
            for r in all_rows:
                w.writerow({k: (round(v, 4) if isinstance(v, float) else v)
                            for k, v in r.items()})
        print("\nCSV: %s" % args.csv)


if __name__ == "__main__":
    main()
