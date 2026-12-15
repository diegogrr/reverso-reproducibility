"""Figure 3.a runs (initial_cwin_bench): gain and per-sample distributions.

In this suite every Criterion sample is a single iteration (Flat mode, CPU
time), and sample.json keeps the samples in collection order. Besides the gain
G = 100 * (t_v1 / t_vr - 1) by Criterion's median and mean (estimates.json, as
in the diary since 31/08), the script reads the samples: G by low quantiles,
the width of each distribution (p50 / p1) and the median of each tenth of the
samples, in collection order, which shows drift within a run.

    python -I projeto/analisar-figura3a.py <run folder> [...]
    python -I projeto/analisar-figura3a.py --detalhe <run folder> [...]
    python -I projeto/analisar-figura3a.py --bateria resultados/diagnostico-3a_<stamp>
    python -I projeto/analisar-figura3a.py --mediana <run folder> [...]

With --bateria, the runs come from the battery's execucoes.tsv (status 0) and
are grouped by condition and profile, with the median of each cell.
With --mediana, the runs given (one profile) get a final line with the median
of each measure across them, and the range the item 3 chapter's Table 1 uses:
from the lowest to the highest of the four medians of G (Peek and ZC, by
Criterion's median and mean).
"""
import csv
import json
import pathlib
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8")
RES = pathlib.Path(__file__).resolve().parent.parent / "resultados"
GRUPO = "Quiceh_Recv_path"
VARIANTES = [("v1", "Quic_V1_Recv_path"), ("Peek", "Quic_Reverso_Recv_Path_Peek"),
             ("ZC", "Quic_Reverso_Recv_Path_ZC")]
QUANTIS = (0.01, 0.05, 0.10)


def quantil(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    f = int(k)
    c = min(f + 1, len(xs) - 1)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def pasta(run):
    p = pathlib.Path(run)
    return p if p.is_dir() else RES / run


def amostras(run, var):   # µs per iteration, in collection order
    d = json.loads((pasta(run) / "criterion" / GRUPO / var / "10000" / "new" / "sample.json").read_text())
    return [t / i / 1000.0 for t, i in zip(d["times"], d["iters"])]


def estimativa(run, var, qual):   # µs
    d = json.loads((pasta(run) / "criterion" / GRUPO / var / "10000" / "new" / "estimates.json").read_text())
    return d[qual]["point_estimate"] / 1000.0


def duracao(run):
    for linha in (pasta(run) / "ambiente.txt").read_text(encoding="utf-8").splitlines():
        if linha.startswith("duracao_s:"):
            return int(linha.split(":")[1])
    return None


def ganho(a, b):
    return 100.0 * (a / b - 1.0)


def resumo(run):
    s = {k: amostras(run, v) for k, v in VARIANTES}
    r = {"duracao": duracao(run), "v1_med": estimativa(run, VARIANTES[0][1], "median")}
    for k, v in VARIANTES[1:]:
        r[k + "_med"] = ganho(estimativa(run, VARIANTES[0][1], "median"), estimativa(run, v, "median"))
        r[k + "_media"] = ganho(estimativa(run, VARIANTES[0][1], "mean"), estimativa(run, v, "mean"))
        for p in QUANTIS:
            r["%s_p%d" % (k, round(p * 100))] = ganho(quantil(s["v1"], p), quantil(s[k], p))
    for k, _ in VARIANTES:
        r[k + "_largura"] = quantil(s[k], 0.5) / quantil(s[k], 0.01)
    return r


CAMPOS = [("v1 µs", "v1_med", "%.2f"), ("G Peek", "Peek_med", "%.1f"), ("G Peek média", "Peek_media", "%.1f"),
          ("Peek p1", "Peek_p1", "%.1f"), ("Peek p5", "Peek_p5", "%.1f"), ("G ZC", "ZC_med", "%.1f"),
          ("G ZC média", "ZC_media", "%.1f"), ("ZC p1", "ZC_p1", "%.1f"), ("ZC p5", "ZC_p5", "%.1f"),
          ("larg. v1", "v1_largura", "%.2f"), ("larg. Peek", "Peek_largura", "%.2f"),
          ("larg. ZC", "ZC_largura", "%.2f"), ("s", "duracao", "%s")]


def cabecalho(rotulo):
    print(" | ".join([rotulo] + [c[0] for c in CAMPOS]))


def linha(rotulo, r):
    print(" | ".join([rotulo] + [fmt % r[k] if r[k] is not None else "?" for _, k, fmt in CAMPOS]))


def detalhe(run):
    for k, v in VARIANTES:
        xs = amostras(run, v)
        dec = [statistics.median(xs[i * len(xs) // 10:(i + 1) * len(xs) // 10]) for i in range(10)]
        print("%s | %-4s | mín %.2f p1 %.2f p5 %.2f p50 %.2f p90 %.2f | décimos: %s" % (
            pathlib.Path(run).name, k, min(xs), quantil(xs, .01), quantil(xs, .05), quantil(xs, .5),
            quantil(xs, .9), " ".join("%.1f" % d for d in dec)))


def main(args):
    if args and args[0] == "--bateria":
        bat = pathlib.Path(args[1])
        with open(bat / "execucoes.tsv", encoding="utf-8") as f:
            linhas = [l for l in csv.DictReader(f, delimiter="\t") if l["status"] == "0"]
        celulas = {}
        for l in linhas:
            celulas.setdefault((l["condicao"], l["perfil"]), []).append(l)
        print("Medidas por execução: G pela mediana e pela média do Criterion, G pelos percentis 1 e 5 das")
        print("amostras, largura = p50/p1 de cada variante. A linha 'mediana' de cada célula é a mediana das execuções.")
        cabecalho("célula / execução")
        for (cond, perfil) in sorted(celulas, key=lambda c: (c[1], c[0])):
            rs = []
            for l in sorted(celulas[(cond, perfil)], key=lambda l: l["id"]):
                r = resumo(l["pasta"])
                r["duracao"] = duracao(l["pasta"])
                rs.append(r)
                extra = " (ociosa %s%%, carga %s)" % (l["ociosa_pct"], l["carga_ativa"])
                linha("%s %s %s%s" % (cond, perfil, l["pasta"][-16:], extra), r)
            med = {k: statistics.median([r[k] for r in rs if r[k] is not None]) for _, k, _ in CAMPOS}
            linha("%s %s mediana de %d" % (cond, perfil, len(rs)), med)
            print()
        return
    if args and args[0] == "--mediana":
        rs = []
        cabecalho("execução")
        for run in args[1:]:
            rs.append(resumo(run))
            linha(pathlib.Path(run).name, rs[-1])
        med = {k: statistics.median([r[k] for r in rs if r[k] is not None]) for _, k, _ in CAMPOS}
        linha("mediana de %d" % len(rs), med)
        quatro = [med[k] for k in ("Peek_med", "Peek_media", "ZC_med", "ZC_media")]
        print("medianas sem arredondar: Peek %.4f e %.4f (média), ZC %.4f e %.4f (média)" % tuple(quatro))
        print("faixa da Tabela 1 do item 3: %.1f%% a %.1f%%" % (min(quatro), max(quatro)))
        return
    mostrar = False
    if args and args[0] == "--detalhe":
        mostrar, args = True, args[1:]
    cabecalho("execução")
    for run in args:
        linha(pathlib.Path(run).name, resumo(run))
    if mostrar:
        print()
        for run in args:
            detalhe(run)


if __name__ == "__main__":
    main(sys.argv[1:])
