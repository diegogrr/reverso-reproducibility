#!/usr/bin/env python3
"""Trilha B analysis (docs/methodology.md).

Reads the runs of the Trilha B battery (B1, B2 and B4, through the battery's
execucoes.tsv) and the interleaved runs of item 3 in blocks by variant (night
of 06/12), and reports, per profile:

  1. G, ΔVR and Δv1 per condition, as the mean over the B2 runs, with a 95%
     interval from a two-stage bootstrap: runs resampled with replacement,
     then, inside each run, the block bootstrap of analisar-item3.py (blocks
     of 50 rounds, the same indices for every condition of the run). Beside
     it, the lowest and highest per-run values;
  2. the contrast ΔVR(hold-4x16) − ΔVR(swap-8), the main measure of the AWS
     front, the same way;
  3. cost as a function of d: VReverso time over hold-4xD (d = 4, 8, 16, 24,
     30; four gaps and the same preserved frames in all), fitted by least
     squares on the arrivals above the gaps decrypted without a copy. A slope
     above zero means a cost per arrival; a flat line, a cost per gap
     (problem P3 of the review of 07/12);
  4. the crossing: G over f in the reversed blocks (rev-2 to rev-26, f from
     50% to 96.2%), with f* where the mean curve first crosses zero, by
     linear interpolation, and its interval from the same bootstrap;
  5. Criterion (B1) against the interleaved mode (B2), same binary, in the
     five conditions of B1;
  6. replication across days: the 13 conditions of item 3, 06/12 (two runs
     per profile, 5000 rounds), against 08/12 (B2, 3000 rounds);
  7. B4: the two runs with the processor capped at 99% against the B2 runs
     with the same seeds.

Every run gets its own random stream, seeded from SEED and its folder name
(action A8), and so does every group of runs.

    python -I projeto/analisar-trilha-b.py [--csv out.csv] resultados/bateria-trilha-b_<stamp>
"""
import argparse
import csv
import hashlib
import importlib.util
import math
import pathlib
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
RAIZ = pathlib.Path(__file__).resolve().parent.parent
RES = RAIZ / "resultados"
_spec = importlib.util.spec_from_file_location("analisar_item3", RAIZ / "projeto" / "analisar-item3.py")
ai3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ai3)
V1, V3, REPS, SEED, BLOCK = ai3.V1, ai3.V3, ai3.REPS, ai3.SEED, ai3.BLOCK
br = ai3.br

# Interleaved runs of item 3 in blocks by variant (reproduce.py; the s3
# runs drew every slot together and stay out).
ITEM3 = {
    "performance": ["quic_item3_performance_interleaved-s1_20261207T021258Z",
                    "quic_item3_performance_interleaved-s2_20261207T022040Z"],
    "default": ["quic_item3_default_interleaved-s1_20261207T022834Z",
                "quic_item3_default_interleaved-s2_20261207T023613Z"],
}
COMUNS = ["ordered", "swap-1", "swap-3", "swap-8", "swap-17", "swap-39", "rev-2", "hold-1x16",
          "hold-2x16", "hold-4x16", "hold-8x16", "rev-4", "rev-13"]
HOLD_D = ["hold-4x4", "hold-4x8", "hold-4x16", "hold-4x24", "hold-4x30"]
REV = ["rev-2", "rev-4", "rev-5", "rev-6", "rev-8", "rev-12", "rev-13", "rev-26"]
B1_CONDS = ["ordered", "swap-17", "hold-8x16", "rev-4", "rev-13"]
PERFIS = ["performance", "default"]


def fluxo(*partes):
    """Random generator seeded from SEED and the given names."""
    h = hashlib.sha256("|".join(partes).encode()).hexdigest()
    return np.random.default_rng([SEED, int(h[:8], 16), int(h[8:16], 16)])


def pct(reps):
    return float(np.percentile(reps, 2.5)), float(np.percentile(reps, 97.5))


# --- Runs ------------------------------------------------------------------------------
def intercalada(nome):
    """An interleaved run in blocks by variant: medians and block-bootstrap medians."""
    run = str(RES / nome)
    env = ai3.read_env(run)
    assert env.get("exit_status") == "0", nome
    assert env.get("agrupamento") == "variante", nome
    counts = ai3.read_pilot(run)
    every = ai3.read_rounds(run)
    assert {k[0] for k in every} == {0}, nome
    x = {(v, c): a for (_, v, c), a in every.items()}
    kept = {len(a) for a in x.values()}
    assert len(kept) == 1, nome
    nb = kept.pop() // BLOCK
    pick = fluxo(nome).integers(0, nb, size=(REPS, nb))
    idx = (pick[:, :, None] * BLOCK + np.arange(BLOCK)).reshape(REPS, -1)
    conds = ai3.conditions(env, counts)
    return {
        "nome": nome,
        "env": env,
        "conds": conds,
        "linhas": {c: ai3.counts_row(env, run, c, counts, "intercalado") for c in conds},
        "med": {k: float(np.median(a)) for k, a in x.items()},
        "boot": {k: np.median(a[idx], axis=1) for k, a in x.items()},
    }


def G(e, c):
    return (100 * (e["med"][(V1, c)] / e["med"][(V3, c)] - 1),
            100 * (e["boot"][(V1, c)] / e["boot"][(V3, c)] - 1))


def delta(e, c, v):
    return (100 * (e["med"][(v, c)] / e["med"][(v, "ordered")] - 1),
            100 * (e["boot"][(v, c)] / e["boot"][(v, "ordered")] - 1))


def dvr(e, c):
    return delta(e, c, V3)


def dv1(e, c):
    return delta(e, c, V1)


def contraste(e):
    (a, ra), (b, rb) = dvr(e, "hold-4x16"), dvr(e, "swap-8")
    return a - b, ra - rb


def tempo(e, c, v):   # µs
    return e["med"][(v, c)] / 1e3, e["boot"][(v, c)] / 1e3


def inclinacao(e):
    """VReverso time over the arrivals above the gaps without a copy, hold-4xD."""
    xs = np.array([e["linhas"][c]["chegadas_acima"] - e["linhas"][c]["preservados"] for c in HOLD_D], float)
    ym = np.array([e["med"][(V3, c)] for c in HOLD_D])
    yb = np.array([e["boot"][(V3, c)] for c in HOLD_D])
    xc = xs - xs.mean()
    sp = (xc * (ym - ym.mean())).sum() / (xc ** 2).sum()
    sr = (xc[:, None] * (yb - yb.mean(axis=0))).sum(axis=0) / (xc ** 2).sum()
    return float(sp), sr   # ns per arrival


# --- Groups of runs -----------------------------------------------------------------------
class Grupo:
    """Runs of one profile; one draw of runs and inner replicates for every statistic."""

    def __init__(self, nome, execs):
        self.nome, self.execs = nome, execs
        n = len(execs)
        rng = fluxo("grupo", nome)
        self.sel = rng.integers(0, n, size=(REPS, n))
        self.inner = rng.integers(0, REPS, size=(REPS, n))

    def agregar(self, fn):
        pares = [fn(e) for e in self.execs]
        pts = np.array([p for p, _ in pares], float)
        S = np.array([r for _, r in pares])
        reps = S[self.sel, self.inner].mean(axis=1)
        lo, hi = pct(reps)
        return {"media": float(pts.mean()), "lo": lo, "hi": hi, "min": float(pts.min()),
                "max": float(pts.max()), "pts": pts, "reps": reps}


def com_ic(a, nd=1):
    return "%s (%s a %s)" % (br(a["media"], nd), br(a["lo"], nd), br(a["hi"], nd))


def faixa(a, nd=1):
    return "%s a %s" % (br(a["min"], nd), br(a["max"], nd))


def cruzamento(fs, gs):
    """First f where G goes from positive to zero or below, by linear interpolation."""
    if gs[0] <= 0:
        return -math.inf
    for i in range(len(fs) - 1):
        if gs[i] > 0 and gs[i + 1] <= 0:
            return fs[i] + (fs[i + 1] - fs[i]) * gs[i] / (gs[i] - gs[i + 1])
    return math.inf


def fmt_f(v):
    if v == math.inf:
        return "acima de 96,2%"
    if v == -math.inf:
        return "abaixo de 50%"
    return br(v) + "%"


# --- Report ---------------------------------------------------------------------------------
def ler_bateria(pasta):
    with open(pathlib.Path(pasta) / "execucoes.tsv", encoding="utf-8") as fh:
        linhas = [l for l in csv.DictReader(fh, delimiter="\t") if l["status"] == "0"]
    por_id = {}
    for l in linhas:
        assert l["id"] not in por_id, l["id"]
        por_id[l["id"]] = l["pasta"]
    return por_id


def secao_condicoes(perfil, grupo, csv_linhas):
    conds = grupo.execs[0]["conds"]
    print("\n### %s: G, ΔVR e Δv1 por condição (%d execuções da B2)\n" % (perfil, len(grupo.execs)))
    print("Média das execuções, com IC 95% do bootstrap em dois estágios, e a faixa dos valores por execução.\n")
    print("| Condição | g (%) | f (%) | G (%) | faixa | ΔVReverso (%) | faixa | Δv1 (%) |")
    print("|---|---:|---:|---|---|---|---|---|")
    for c in conds:
        ln = grupo.execs[0]["linhas"][c]
        g = grupo.agregar(lambda e: G(e, c))
        d3 = grupo.agregar(lambda e: dvr(e, c))
        d1 = grupo.agregar(lambda e: dv1(e, c))
        t1 = grupo.agregar(lambda e: tempo(e, c, V1))
        t3 = grupo.agregar(lambda e: tempo(e, c, V3))
        print("| `%s` | %s | %s | %s | %s | %s | %s | %s |" % (
            c, br(ln["g"]), br(ln["f"]), com_ic(g), faixa(g), com_ic(d3), faixa(d3), com_ic(d1)))
        csv_linhas.append({
            "perfil": perfil, "condicao": c, "g": ln["g"], "f": ln["f"], "execucoes": len(grupo.execs),
            "v1_us": t1["media"], "vr_us": t3["media"],
            "G": g["media"], "G_lo": g["lo"], "G_hi": g["hi"], "G_min": g["min"], "G_max": g["max"],
            "dvr": d3["media"], "dvr_lo": d3["lo"], "dvr_hi": d3["hi"], "dvr_min": d3["min"], "dvr_max": d3["max"],
            "dv1": d1["media"], "dv1_lo": d1["lo"], "dv1_hi": d1["hi"],
        })


def secao_contraste(perfil, grupo):
    a = grupo.agregar(contraste)
    print("\n### %s: contraste ΔVR(`hold-4x16`) − ΔVR(`swap-8`), em pontos\n" % perfil)
    print("- Média %s; por execução: %s." % (com_ic(a, 2), "; ".join(
        "%s %s" % (e["nome"].split("_")[-1], br(p, 2)) for e, p in zip(grupo.execs, a["pts"]))))
    print("- Execuções com o contraste acima de zero: %d de %d." % (int((a["pts"] > 0).sum()), len(a["pts"])))


def secao_d(perfil, grupo):
    e0 = grupo.execs[0]
    print("\n### %s: custo em função de d (quatro lacunas, `hold-4xD`)\n" % perfil)
    print("| Condição | d | g (%) | f (%) | chegadas acima sem cópia | quadros preservados | ΔVReverso (%) | G (%) |")
    print("|---|---:|---:|---:|---:|---:|---|---|")
    for c in HOLD_D:
        ln = e0["linhas"][c]
        d3 = grupo.agregar(lambda e: dvr(e, c))
        g = grupo.agregar(lambda e: G(e, c))
        print("| `%s` | %s | %s | %s | %d | %d | %s | %s |" % (
            c, c.split("x")[1], br(ln["g"]), br(ln["f"]), ln["chegadas_acima"] - ln["preservados"],
            ln["preservados"], com_ic(d3), com_ic(g)))
    s = grupo.agregar(inclinacao)
    print("\nInclinação do tempo do VReverso sobre as chegadas acima das lacunas sem cópia, por mínimos "
          "quadrados nas cinco condições: %s ns por chegada (faixa por execução: %s)."
          % (com_ic(s, 0), faixa(s, 0)))


def secao_cruzamento(perfil, grupo):
    e0 = grupo.execs[0]
    fs = [e0["linhas"][c]["f"] for c in REV]
    assert fs == sorted(fs), fs
    print("\n### %s: cruzamento nos blocos invertidos\n" % perfil)
    print("| Condição | f (%) | G (%) | faixa | execuções com G > 0 |")
    print("|---|---:|---|---|---:|")
    curvas = []
    for c in REV:
        g = grupo.agregar(lambda e: G(e, c))
        curvas.append(g)
        print("| `%s` | %s | %s | %s | %d de %d |" % (
            c, br(e0["linhas"][c]["f"]), com_ic(g), faixa(g), int((g["pts"] > 0).sum()), len(g["pts"])))
    medio = [g["media"] for g in curvas]
    reps = np.array([g["reps"] for g in curvas])          # conditions x replicates
    fr = np.array([cruzamento(fs, reps[:, i]) for i in range(reps.shape[1])])
    finitos = fr[np.isfinite(fr)]
    por_exec = [cruzamento(fs, [G(e, c)[0] for c in REV]) for e in grupo.execs]
    print("\nf* pela curva média: %s. Nas réplicas do bootstrap: %s; %d de %d réplicas sem cruzamento até 96,2%%."
          % (fmt_f(cruzamento(fs, medio)),
             # "nearest": replicates without a crossing are infinite, and interpolating them gives nan
             ("percentis 2,5 e 97,5 de %s e %s" % tuple(fmt_f(v) for v in np.percentile(fr, [2.5, 97.5], method="nearest")))
             if len(finitos) else "nenhuma cruza", int(np.isposinf(fr).sum()), len(fr)))
    print("f* por execução: %s." % "; ".join("%s %s" % (e["nome"].split("_")[-1], fmt_f(v))
                                              for e, v in zip(grupo.execs, por_exec)))
    reversoes = [c for c, a, b in zip(REV[1:], medio[:-1], medio[1:]) if b > a]
    if reversoes:
        print("A curva média sobe em: %s." % ", ".join("`%s`" % c for c in reversoes))


def secao_criterion(perfil, grupo, b1):
    print("\n### %s: Criterion (B1) contra o modo intercalado (B2), mesmo binário\n" % perfil)
    print("| Condição | G, Criterion, v3 primeiro | G, Criterion, v1 primeiro | G, intercalado | "
          "ΔVR, Criterion, v3 / v1 primeiro | ΔVR, intercalado | v1 (µs), Criterion v3 / v1 | v1 (µs), intercalado |")
    print("|---|---|---|---|---|---|---|---|")
    linhas = {}
    for ordem, nome in b1:
        env, rows = ai3.analyse(str(RES / nome), fluxo(nome))
        linhas[ordem] = {r["condicao"]: r for r in rows}
    for c in B1_CONDS:
        g = grupo.agregar(lambda e: G(e, c))
        d3 = grupo.agregar(lambda e: dvr(e, c))
        t1 = grupo.agregar(lambda e: tempo(e, c, V1))
        a, b = linhas["v3"][c], linhas["v1"][c]
        print("| `%s` | %s (%s a %s) | %s (%s a %s) | %s | %s / %s | %s | %s / %s | %s |" % (
            c, br(a["G"]), br(a["G_lo"]), br(a["G_hi"]), br(b["G"]), br(b["G_lo"]), br(b["G_hi"]), com_ic(g),
            br(a["dvr"]), br(b["dvr"]), com_ic(d3), br(a["t_v1_us"], 2), br(b["t_v1_us"], 2), br(t1["media"], 2)))


def secao_dias(perfil, grupo, item3):
    print("\n### %s: réplica entre dias, 06/12 (item 3) contra 08/12 (B2)\n" % perfil)
    print("06/12: média das duas execuções em blocos por variante, 5000 rodadas, com os dois valores. "
          "08/12: média da B2 com IC 95%. Diferença: 08/12 menos 06/12.\n")
    print("| Condição | G, 06/12 | G, 08/12 | diferença | ΔVR, 06/12 | ΔVR, 08/12 | diferença |")
    print("|---|---|---|---:|---|---|---:|")
    for c in COMUNS:
        g6 = [G(e, c)[0] for e in item3]
        d6 = [dvr(e, c)[0] for e in item3]
        g8 = grupo.agregar(lambda e: G(e, c))
        d8 = grupo.agregar(lambda e: dvr(e, c))
        print("| `%s` | %s (%s) | %s | %s | %s (%s) | %s | %s |" % (
            c, br(np.mean(g6)), " e ".join(br(v) for v in g6), com_ic(g8), br(g8["media"] - np.mean(g6)),
            br(np.mean(d6)), " e ".join(br(v) for v in d6), com_ic(d8), br(d8["media"] - np.mean(d6))))
    c6 = [contraste(e)[0] for e in item3]
    c8 = grupo.agregar(contraste)
    print("\nContraste: 06/12 %s (%s); 08/12 %s." % (br(np.mean(c6), 2), " e ".join(br(v, 2) for v in c6), com_ic(c8, 2)))


def secao_b4(pares):
    print("\n### performance: B4, teto de 99%, contra a B2 com as mesmas sementes\n")
    print("| Semente | Execução | v1 em ordem (µs) | VReverso em ordem (µs) | G em ordem (%) | contraste | G `rev-4` | G `rev-13` |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for sem, b2, b4 in pares:
        for rot, e in (("B2, teto 100%", b2), ("B4, teto 99%", b4)):
            print("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
                sem, rot, br(tempo(e, "ordered", V1)[0], 2), br(tempo(e, "ordered", V3)[0], 2),
                br(G(e, "ordered")[0]), br(contraste(e)[0], 2), br(G(e, "rev-4")[0]), br(G(e, "rev-13")[0])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("bateria")
    a = ap.parse_args()
    por_id = ler_bateria(a.bateria)
    print("# Trilha B: análise (B5)\n")
    print("Gerado por `projeto/analisar-trilha-b.py` a partir de `%s` (execuções com status 0) e das execuções "
          "intercaladas do item 3 em blocos por variante. AMD Ryzen 5 5500U (notebook 2); cada execução tem o seu "
          "`ambiente.txt` em `resultados/`. Bootstrap: blocos de %d rodadas, %d réplicas, %d rodadas iniciais "
          "descartadas, semente %d combinada com o nome de cada execução e de cada grupo."
          % (pathlib.Path(a.bateria).as_posix(), BLOCK, REPS, ai3.DISCARD, SEED))
    csv_linhas = []
    grupos = {}
    for perfil in PERFIS:
        ids = sorted(i for i in por_id if i.startswith("B2-%s-" % perfil))
        execs = [intercalada(por_id[i]) for i in ids]
        grupos[perfil] = Grupo("B2-" + perfil, execs)
        print("\n## Perfil %s\n" % perfil)
        print("Execuções da B2: %s." % ", ".join("`%s`" % e["nome"] for e in execs))
        secao_condicoes(perfil, grupos[perfil], csv_linhas)
        secao_contraste(perfil, grupos[perfil])
        secao_d(perfil, grupos[perfil])
        secao_cruzamento(perfil, grupos[perfil])
        b1 = [(o, por_id["B1-%s-%s" % (perfil, o)]) for o in ("v3", "v1")]
        secao_criterion(perfil, grupos[perfil], b1)
        secao_dias(perfil, grupos[perfil], [intercalada(n) for n in ITEM3[perfil]])
    b2p = {e["env"]["semente"]: e for e in grupos["performance"].execs}
    pares = []
    for i in sorted(i for i in por_id if i.startswith("B4-")):
        e4 = intercalada(por_id[i])
        pares.append((e4["env"]["semente"], b2p[e4["env"]["semente"]], e4))
    secao_b4(pares)
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(csv_linhas[0]))
            w.writeheader()
            w.writerows(csv_linhas)


if __name__ == "__main__":
    main()
