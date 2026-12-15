#!/usr/bin/env python3
"""Width of every Criterion benchmark of the Trilha B battery (B1).

For each B1 run listed in the battery's execucoes.tsv, and for each condition
and variant, prints the median of the per-iteration times, the 1st
percentile, the width (median over 1st percentile) and the lowest and highest
median of the ten tenths of the samples, in collection order. Benchmarks whose
width exceeds LIMITE are marked: see the sensitivity analysis in the paper. The limit was set after looking at the data; stable benchmarks
of the same runs sit between 1,04 and 1,07. The coincidence of position 03
with a Windows update comes from the Windows event logs, not from this script.

    python -I projeto/trilha-b/larguras-criterion.py resultados/bateria-trilha-b_<stamp> \
        > projeto/trilha-b/larguras-criterion.txt

Written from the check script of 09/12, which stayed outside the repository.
"""
import csv
import json
import pathlib
import statistics
import sys

LIMITE = 1.07
CONDICOES = ["ordered", "swap-17", "hold-8x16", "rev-4", "rev-13"]
VARIANTES = [("VReverso", "Quic_V3_Recv_Path"), ("QUIC v1", "Quic_V1_Recv_path")]


def br(x, casas):
    return ("%.*f" % (casas, x)).replace(".", ",")


def amostras(pasta, variante, condicao):
    """Per-iteration times of one benchmark, in µs, in collection order."""
    p = pasta / "criterion" / "Item3_Recv_path" / variante / condicao / "new" / "sample.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    return [t / n / 1000 for t, n in zip(d["times"], d["iters"])]


def quantil(xs, q):
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    bateria = pathlib.Path(sys.argv[1])
    raiz = bateria.parent
    with open(bateria / "execucoes.tsv", encoding="utf-8", newline="") as fh:
        linhas = [l for l in csv.DictReader(fh, delimiter="\t")
                  if l["id"].startswith("B1-") and l["status"] == "0"]
    print("# Larguras dos benchmarks do Criterion na B1 (%s)" % bateria.name)
    print()
    print("Largura: mediana sobre o percentil 1 dos tempos por iteração. Critério: "
          "largura acima de %s; fixado depois de ver os dados." % br(LIMITE, 2))
    print("Décimos: menor e maior mediana dos dez décimos das amostras, na ordem da coleta (µs).")
    fora = []
    for l in linhas:
        pasta = raiz / l["pasta"]
        print()
        print("## Posição %s, %s (%s a %s UTC): %s" % (
            l["posicao"], l["id"], l["inicio_utc"], l["fim_utc"], l["pasta"]))
        print()
        print("| Condição | Variante | Mediana | Percentil 1 | Largura | Décimos | Acima do critério |")
        print("|---|---|---:|---:|---:|---|---|")
        for condicao in CONDICOES:
            for nome, variante in VARIANTES:
                xs = amostras(pasta, variante, condicao)
                med, p1 = statistics.median(xs), quantil(xs, 0.01)
                n = len(xs)
                dec = [statistics.median(xs[i * n // 10:(i + 1) * n // 10]) for i in range(10)]
                largura = med / p1
                acima = largura > LIMITE
                if acima:
                    fora.append("posição %s (%s), %s do %s, %s" % (
                        l["posicao"], l["id"], condicao, nome, br(largura, 2)))
                print("| `%s` | %s | %s | %s | %s | %s a %s | %s |" % (
                    condicao, nome, br(med, 1), br(p1, 1), br(largura, 2),
                    br(min(dec), 1), br(max(dec), 1), "sim" if acima else "não"))
    print()
    print("Acima do critério (%d benchmarks):" % len(fora))
    for item in fora:
        print("- " + item)


if __name__ == "__main__":
    main()
