#!/usr/bin/env python3
"""
Le a saida do Criterion produzida por run-bench e monta a tabela de comparacao
QUIC v1 x QUIC VReverso.

Duas leituras que e preciso nao confundir:

1. MEDIANA x MEDIA. O console do Criterion imprime a MEDIA; este script mostra
   as duas. A distribuicao e assimetrica a direita (o Criterion costuma marcar
   6-8% de outliers), entao media > mediana. O ganho RELATIVO sai praticamente
   igual nas duas leituras -- o que e, por si, um bom sinal de robustez.

2. TEMPO x VAZAO. O artigo mistura as duas formas:

       ganho_tempo = (t_v1 - t_vr) / t_v1        reducao do tempo de processamento
       ganho_vazao = (t_v1 / t_vr) - 1           aumento da vazao

   Sao numeros diferentes para o mesmo dado: uma reducao de 23,1% no tempo e um
   aumento de 30,0% na vazao. O ~30% de manchete (Fig. 3a) e de VAZAO; o ~26%
   da Fig. 3b e reducao de TEMPO. Confundir os dois inverte a conclusao.

Linha de base (QUIC v1): todo nome com "v1" -- "Quic_V1_Recv_path" em
initial_cwin_bench e quic_benchmarks -- e o nome "H3" puro, que e como a suite
h3_benchmarks chama o HTTP/3 sobre QUIC v1 (o VReverso la e "H3_with_QUIC_V3").

Uso:  python analisar-criterion.py <dir_do_run> [...]
"""
import json
import os
import re
import sys


def linha_de_base(nome):
    """True para a variante QUIC v1 de qualquer uma das tres suites."""
    return bool(re.search(r"v1", nome, re.I)) or nome == "H3"


def carregar(raiz):
    """Devolve {(grupo, bench, param): dict_de_estimativas} a partir de um run."""
    out = {}
    for dirpath, _dirnames, filenames in os.walk(raiz):
        if "estimates.json" not in filenames:
            continue
        # .../criterion/<grupo>/<bench>/<param>/new/estimates.json
        partes = dirpath.replace("\\", "/").split("/")
        if partes[-1] != "new":
            continue
        try:
            idx = partes.index("criterion")
        except ValueError:
            continue
        chave = tuple(partes[idx + 1:-1])
        with open(os.path.join(dirpath, "estimates.json")) as fh:
            out[chave] = json.load(fh)
    return out


def ns(est, campo="median"):
    e = est[campo]
    return (
        e["point_estimate"],
        e["confidence_interval"]["lower_bound"],
        e["confidence_interval"]["upper_bound"],
    )


def fmt(v):
    """ns -> unidade legivel."""
    if v < 1e3:
        return "%.1f ns" % v
    if v < 1e6:
        return "%.2f us" % (v / 1e3)
    return "%.3f ms" % (v / 1e6)


def main(dirs):
    for d in dirs:
        dados = carregar(d)
        if not dados:
            print("[%s] nenhum estimates.json encontrado" % d)
            continue
        print("\n" + "=" * 78)
        print(d)
        print("=" * 78)

        amb = os.path.join(d, "ambiente.txt")
        if os.path.exists(amb):
            with open(amb, encoding="utf-8", errors="replace") as fh:
                linhas = fh.read().splitlines()
            for pad in ("model name", "suite:", "perfil:", "commit:", "cpufreq:"):
                for linha in linhas:
                    if pad in linha:
                        print("  " + linha.strip())
                        break

        # Agrupa por parametro (tamanho do payload); separa v1 de VReverso.
        porparam = {}
        for chave, est in dados.items():
            bench = chave[-2] if len(chave) >= 2 else chave[0]
            param = chave[-1]
            porparam.setdefault(param, {})[bench] = est

        print("\n  O console do Criterion imprime a MEDIA. A distribuicao e")
        print("  assimetrica a direita, entao media > mediana; o ganho relativo")
        print("  sai praticamente igual nas duas leituras.\n")
        print("  %9s  %-32s %12s %12s  %s"
              % ("payload", "variante", "mediana", "media", "IC95% da mediana"))
        print("  " + "-" * 92)

        for param in sorted(porparam, key=lambda p: int(p) if p.isdigit() else 0):
            benches = porparam[param]
            v1 = v1_mu = None
            for nome, est in sorted(benches.items()):
                m, lo, hi = ns(est)
                mu, _, _ = ns(est, "mean")
                print("  %9s  %-32s %12s %12s  [%s .. %s]"
                      % (param, nome, fmt(m), fmt(mu), fmt(lo), fmt(hi)))
                if linha_de_base(nome):
                    v1, v1_mu = m, mu
            if v1:
                print()
                for nome, est in sorted(benches.items()):
                    if linha_de_base(nome):
                        continue
                    m, _, _ = ns(est)
                    mu, _, _ = ns(est, "mean")
                    print("  %9s  -> %-29s mediana: tempo %+5.1f%%  vazao %+6.1f%%"
                          % ("", nome, (v1 - m) / v1 * 100, (v1 / m - 1) * 100))
                    print("  %9s     %-29s media:   tempo %+5.1f%%  vazao %+6.1f%%"
                          % ("", "", (v1_mu - mu) / v1_mu * 100,
                             (v1_mu / mu - 1) * 100))
            print()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    main(sys.argv[1:])
