#!/usr/bin/env python3
"""Analysis of the AWS front (docs/methodology.md).

Written and committed before any EC2 run of blocks E1 and E2 was read. For
every instance folder under resultados-aws/ it checks the technical validity
of each run (V1 to V5) and, for the valid ones, reports:

  E1  the main paired contrast,
        100 * (median VR(hold-4x16) - median VR(swap-8)) / median VR(ordered),
      on the CPU time per flight of VReverso, with the 95% interval of the
      block bootstrap of analisar-item3.py (first 100 rounds left out, blocks
      of 50 whole rounds with the same indices for every condition, 2000
      replicates, seed 20261206, drawn afresh for each run); G in order, in
      rev-4 and in rev-13; the paired contrasts of G between consecutive
      points of each pattern; the alerts of section 5;
  E2  G of the Peek and ZC variants in Figure 3.a (initial window of 10
      packets), the median as the main estimator and the mean as sensitivity;
      per instance, the median of the runs of each profile and
      D = G(default) - G(performance).

Before reading any EC2 run it recomputes the contrast of the two notebook
runs that section 3 of the plan fixed as references, and stops if they differ
from 5,21 (4,54 a 5,82) and 4,33 (3,46 a 5,35).

The per-condition table of each E1 run comes from analisar-item3.py itself,
unchanged, called once per run, so that its intervals do not depend on which
other runs are analysed alongside.

Usage: python -I projeto/frente-aws/analisar-aws.py [--csv out.csv]
           [--ref-e2 run ...] [instance folder ...]
"""
import argparse
import csv
import glob
import importlib.util
import json
import os
import re
import sys

import numpy as np

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location(
    "analisar_item3", os.path.join(RAIZ, "projeto", "analisar-item3.py"))
ai3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ai3)
br = ai3.br

# Fixed by the plan before measuring (sections 3, 4.2 and 5).
NOTEBOOK = [
    ("resultados/quic_item3_performance_interleaved-s1_20261207T021258Z", (5.21, 4.54, 5.82)),
    ("resultados/quic_item3_performance_interleaved-s2_20261207T022040Z", (4.33, 3.46, 5.35)),
]
REF_E2 = [
    "resultados/initial_cwin_bench_default_20260831T120650Z",
    "resultados/initial_cwin_bench_performance_20260831T121611Z",
]
CONDICOES = ["ordered", "swap-1", "swap-3", "swap-8", "swap-17", "swap-39", "rev-2",
             "hold-1x16", "hold-2x16", "hold-4x16", "hold-8x16", "rev-4", "rev-13"]
PADROES = [
    ("trocas", ["ordered", "swap-1", "swap-3", "swap-8", "swap-17", "swap-39"]),
    ("retenções", ["ordered", "hold-1x16", "hold-2x16", "hold-4x16", "hold-8x16"]),
    ("blocos invertidos", ["ordered", "rev-2", "rev-4", "rev-13"]),
]
RODADAS = 5000
SHA_CAMADAS = "402589ed595b80d92cea13f2b6875ba3747b9f837191f19cd5c333d1fad7c47d"
SHA_E1 = "ac8e2149aeeda20465e3812315ef50859261df05cbb9a9bb4d31710a1fbc9bd5"
SHA_E2 = {"default": "4609b987f80da420901f00f3f562038c73218c943858ae2a0453a22f1d8aa10f",
          "performance": "8687b334a48ecaecfbf59be717ed5f45204d100fd46cbab0e7639c983d6309ec"}
NOME_E2 = {"default": "initial_cwin_bench-210aa6d4a5848ee4",
           "performance": "initial_cwin_bench-256785015bc9346e"}
ALERTA_IC = 5.9        # width of the 95% interval of G, in points
ALERTA_SEMENTES = 5.7  # difference of G between the two seeds of an instance
GRUPO_E2 = "Quiceh_Recv_path"
VARIANTES_E2 = [("Peek", "Quic_Reverso_Recv_Path_Peek"), ("ZC", "Quic_Reverso_Recv_Path_ZC")]
BASE_E2 = "Quic_V1_Recv_path"


def ler_chaves(path):
    """{key: value} from 'key: value' lines; the first occurrence wins."""
    out = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                key, sep, value = line.strip().partition(": ")
                if sep:
                    out.setdefault(key.strip(), value.strip())
    return out


def ci(reps):
    return np.percentile(reps, 2.5), np.percentile(reps, 97.5)


def replicas(run):
    """Point medians and bootstrap medians per (variant, condition).

    The same draw as analisar-item3.py makes for a run analysed alone: a new
    generator with its seed, blocks of whole rounds, the same indices for
    every condition and both variants.
    """
    every = ai3.read_rounds(run)
    x = {(v, c): a for (r, v, c), a in every.items() if r == 0}
    kept = {len(a) for a in x.values()}
    assert len(kept) == 1, kept
    nb = kept.pop() // ai3.BLOCK
    rng = np.random.default_rng(ai3.SEED)
    pick = rng.integers(0, nb, size=(ai3.REPS, nb))
    idx = (pick[:, :, None] * ai3.BLOCK + np.arange(ai3.BLOCK)).reshape(ai3.REPS, -1)
    med = {k: np.median(a) for k, a in x.items()}
    boot = {k: np.median(a[idx], axis=1) for k, a in x.items()}
    return x, med, boot


def contraste(m):
    v3 = ai3.V3
    return 100 * (m[(v3, "hold-4x16")] - m[(v3, "swap-8")]) / m[(v3, "ordered")]


def ganho(m, c):
    return 100 * (m[(ai3.V1, c)] / m[(ai3.V3, c)] - 1)


def com_ic(point, lo, hi, nd=1):
    return "%s (%s a %s)" % (br(point, nd), br(lo, nd), br(hi, nd))


def plural(n, um, varios):
    return "%d %s" % (n, um if n == 1 else varios)


def posicao(lo, hi):
    return "acima de zero" if lo > 0 else ("abaixo de zero" if hi < 0 else "contém zero")


def conferir_notebook():
    print("## Conferência do procedimento nas execuções de referência do notebook\n")
    for rel, (p0, lo0, hi0) in NOTEBOOK:
        _, med, boot = replicas(os.path.join(RAIZ, rel))
        p, (lo, hi) = contraste(med), ci(contraste(boot))
        ok = (round(p, 2), round(lo, 2), round(hi, 2)) == (p0, lo0, hi0)
        print("- `%s`: contraste %s; pré-registrado %s; %s."
              % (os.path.basename(rel), com_ic(p, lo, hi, 2), com_ic(p0, lo0, hi0, 2),
                 "confere" if ok else "NÃO CONFERE"))
        if not ok:
            sys.exit("o procedimento não reproduz a referência do notebook; nada foi analisado")
    print()


def estado_cpu(linha):
    v = [int(t) for t in linha.split()[1:9]]
    return v, sum(v)


def roubado(antes, depois):
    (a, ta), (b, tb) = estado_cpu(antes), estado_cpu(depois)
    return 100 * (b[7] - a[7]) / (tb - ta) if tb > ta else float("nan")


def sha_executado(env_path, suite):
    with open(env_path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = re.match(r"([0-9a-f]{64})\s+(\S*/deps/%s-\S+)$" % suite, line.strip())
            if m:
                return m.group(1)
    return None


def validade(run, inst):
    """(block, id, profile, [(check, ok, detail)]) for one run folder."""
    amb = ler_chaves(os.path.join(run, "ambiente.txt"))
    aws = ler_chaves(os.path.join(run, "ambiente-aws.txt"))
    bloco, rid = aws.get("bloco", "?"), aws.get("id", "?")
    perfil = amb.get("perfil", "?").split()[0]
    checks = []
    # V1: exit status and complete outputs.
    falta = []
    if amb.get("exit_status") != "0":
        falta.append("exit_status %s" % amb.get("exit_status", "ausente"))
    if bloco == "E1":
        try:
            every = ai3.read_rounds(run)
            esperado = {(0, v, c) for v in (ai3.V1, ai3.V3) for c in CONDICOES}
            if set(every) != esperado:
                falta.append("condições ou variantes diferentes das 13 x 2 do desenho")
            elif {len(a) for a in every.values()} != {RODADAS - ai3.DISCARD}:
                falta.append("rodadas diferentes de %d" % RODADAS)
        except (OSError, AssertionError, KeyError, ValueError) as e:
            falta.append("amostras.csv ilegível (%s)" % e.__class__.__name__)
        semente = re.search(r"-s(\d+)$", rid)
        desenho = {"perfil": perfil == "performance", "rodadas": amb.get("rodadas") == str(RODADAS),
                   "agrupamento": amb.get("agrupamento") == "variante",
                   "semente": bool(semente) and amb.get("semente") == semente.group(1)}
        falta += ["%s fora do desenho" % k for k, ok in desenho.items() if not ok]
    elif bloco == "E2":
        n = len(glob.glob(os.path.join(run, "criterion", GRUPO_E2, "*", "10000", "new", "estimates.json")))
        if n != 3:
            falta.append("%d estimativas do Criterion, e não 3" % n)
    checks.append(("V1", not falta, "; ".join(falta) or "completa"))
    # V2: telemetry present.
    idle = aws.get("ociosa_antes_pct", "")
    c1a, c1b = aws.get("cpu1_stat_antes", ""), aws.get("cpu1_stat_depois", "")
    sha = aws.get("binario_sha256", "")
    falta = []
    if not (idle.isdigit() and int(idle) >= 70):
        falta.append("ociosidade %s" % (idle or "ausente"))
    if not (c1a.startswith("cpu1 ") and c1b.startswith("cpu1 ")):
        falta.append("contadores da CPU 1 ausentes")
    if not aws.get("imagem", "").startswith("sha256:"):
        falta.append("ID da imagem ausente")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        falta.append("SHA-256 do binário ausente")
    checks.append(("V2", not falta, "; ".join(falta) or "ociosa %s%%" % idle))
    # V3: steal on CPU 1, recomputed from the counters.
    st = roubado(c1a, c1b) if c1a.startswith("cpu1 ") and c1b.startswith("cpu1 ") else float("nan")
    checks.append(("V3", st <= 1, "roubado %s%% (registrado %s%%)" % (br(st, 3), aws.get("roubado_cpu1_pct", "?"))))
    # V4: no new out-of-memory line in dmesg.
    oom = aws.get("oom_no_dmesg_antes_depois", "").split()
    checks.append(("V4", len(oom) == 2 and oom[0] == oom[1], "dmesg %s" % (" -> ".join(oom) or "ausente")))
    # V5: image and binary as in section 4.2.
    falta = []
    if inst.get("camadas_sha256") != SHA_CAMADAS:
        falta.append("camadas da imagem diferentes")
    if bloco == "E1":
        executado = sha_executado(os.path.join(run, "ambiente.txt"), "quic_item3")
        if executado != SHA_E1 or sha != SHA_E1:
            falta.append("quic_item3 %s" % (executado or "sem SHA-256"))
    elif bloco == "E2":
        if sha != SHA_E2.get(perfil):
            falta.append("initial_cwin_bench %s" % sha)
        if os.path.basename(amb.get("binario", "")) != NOME_E2.get(perfil):
            falta.append("nome do binário %s" % amb.get("binario", "ausente"))
    checks.append(("V5", not falta, "; ".join(falta) or "camadas e binário conferem"))
    return bloco, rid, perfil, checks, aws


def ganhos_e2(run):
    est = {}
    for nome in [BASE_E2] + [d for _, d in VARIANTES_E2]:
        with open(os.path.join(run, "criterion", GRUPO_E2, nome, "10000", "new", "estimates.json")) as fh:
            est[nome] = json.load(fh)
    out = {}
    for rotulo, nome in VARIANTES_E2:
        for e in ("median", "mean"):
            out[(rotulo, e)] = 100 * (est[BASE_E2][e]["point_estimate"] / est[nome][e]["point_estimate"] - 1)
    return out


def analisar_e1(run, rid):
    env, rows = ai3.analyse(run, np.random.default_rng(ai3.SEED))
    x, med, boot = replicas(run)
    by = {r["condicao"]: r for r in rows}
    for c in CONDICOES:  # the same draw as analisar-item3.py
        lo, hi = ci(ganho(boot, c))
        assert abs(lo - by[c]["G_lo"]) < 1e-9 and abs(hi - by[c]["G_hi"]) < 1e-9, c
    res = {"id": rid, "env": env, "rows": rows, "by": by,
           "contraste": (contraste(med),) + ci(contraste(boot)),
           "largura_max": max((r["G_hi"] - r["G_lo"], r["condicao"]) for r in rows),
           "deriva_max": max((max(abs(r["deriva_v1"]), abs(r["deriva_vr"])), r["condicao"]) for r in rows),
           "padroes": []}
    for nome, seq in PADROES:
        passos = []
        for a, b in zip(seq, seq[1:]):
            d = ganho(boot, b) - ganho(boot, a)
            passos.append((a, b, ganho(med, b) - ganho(med, a)) + ci(d))
        liquida = ganho(boot, seq[0]) - ganho(boot, seq[-1])
        res["padroes"].append((nome, seq, passos,
                               (ganho(med, seq[0]) - ganho(med, seq[-1]),) + ci(liquida)))
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", help="write the per-condition rows of every valid E1 run here")
    ap.add_argument("--ref-e2", nargs="+", default=REF_E2,
                    help="notebook runs of Figure 3.a used as reference")
    ap.add_argument("instancias", nargs="*")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    instancias = args.instancias or sorted(
        d for d in glob.glob(os.path.join(RAIZ, "resultados-aws", "*_*_host-*")) if os.path.isdir(d))

    print("# Frente AWS: análise das execuções\n")
    print("Gerado por `projeto/frente-aws/analisar-aws.py`, fixado antes da leitura de E1 e E2 "
          "(docs/methodology.md).\n")
    conferir_notebook()

    alocacoes, e1, e2, csv_rows = [], {}, {}, []
    for inst_dir in instancias:
        nome = os.path.basename(os.path.normpath(inst_dir))
        inst = ler_chaves(os.path.join(inst_dir, "ambiente-instancia.txt"))
        fim = open(os.path.join(inst_dir, "fim.txt")).read().strip() if os.path.exists(
            os.path.join(inst_dir, "fim.txt")) else "sem fim.txt"
        execs = []
        if os.path.exists(os.path.join(inst_dir, "execucoes.tsv")):
            with open(os.path.join(inst_dir, "execucoes.tsv"), encoding="utf-8") as fh:
                execs = list(csv.DictReader(fh, delimiter="\t"))
        alocacoes.append((nome, inst, fim, execs))
        for run in sorted(glob.glob(os.path.join(inst_dir, "*_*_*"))):
            if not os.path.isfile(os.path.join(run, "ambiente-aws.txt")):
                continue
            bloco, rid, perfil, checks, aws = validade(run, inst)
            valida = all(ok for _, ok, _ in checks)
            item = {"run": run, "bloco": bloco, "id": rid, "perfil": perfil, "checks": checks,
                    "valida": valida, "tentativa": aws.get("tentativa", "?"),
                    "valida_instancia": aws.get("valida_v1_a_v4", "?")}
            if bloco == "E1":
                e1.setdefault(nome, []).append(item)
                if valida:
                    item["res"] = analisar_e1(run, rid)
                    for r in item["res"]["rows"]:
                        csv_rows.append(dict(r, instancia=nome, id=rid))
            elif bloco == "E2":
                e2.setdefault(nome, []).append(item)
                if valida:
                    item["g"] = ganhos_e2(run)

    print("## Alocações\n")
    print("| Instância | Zona | CPU | Execuções (bloco: tentativas) | Fim |")
    print("|---|---|---|---|---|")
    for nome, inst, fim, execs in alocacoes:
        cont = {}
        for e in execs:
            cont.setdefault(e["bloco"], []).append("%s/t%s %s" % (e["id"], e["tentativa"],
                                                                 "válida" if e["valida"] == "sim" else "inválida"))
        resumo = "; ".join("%s: %s" % (b, ", ".join(v)) for b, v in cont.items()) or "nenhuma"
        print("| `%s` | %s | %s | %s | %s |" % (inst.get("instancia", nome), inst.get("zona", "?"),
                                              inst.get("cpu", "?"), resumo, fim))

    print("\n## Validade técnica (V1 a V5), recalculada dos arquivos\n")
    print("| Instância | Execução | Tentativa | V1 | V2 | V3 | V4 | V5 | Válida | Na instância |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for nome in sorted(set(e1) | set(e2)):
        for it in e1.get(nome, []) + e2.get(nome, []):
            cel = ["%s%s" % ("ok" if ok else "FALHA", "" if ok else ": " + det) for _, ok, det in it["checks"]]
            print("| `%s` | %s | %s | %s | %s | %s |" % (nome.split("_")[-1], it["id"], it["tentativa"],
                                                       " | ".join(cel), "sim" if it["valida"] else "não",
                                                       it["valida_instancia"]))
    print("\nDetalhes de V3 por execução: "
          + "; ".join("%s %s, %s" % (n.split("_")[-1], it["id"], it["checks"][2][2])
                      for n in sorted(set(e1) | set(e2)) for it in e1.get(n, []) + e2.get(n, []))
          + ".")

    # --- E1, main question ---------------------------------------------------------
    validas = [(n, it) for n in sorted(e1) for it in e1[n] if it["valida"]]
    print("\n## E1, pergunta principal: ΔVR(`hold-4x16`) − ΔVR(`swap-8`), em pontos\n")
    print("Referência do notebook: 5,21 (4,54 a 5,82) na semente 1 e 4,33 (3,46 a 5,35) na semente 2.\n")
    print("| Instância | Zona | Execução | Contraste (IC 95%) | Posição do IC |")
    print("|---|---|---|---|---|")
    contagem, por_inst = {}, {}
    for n, it in validas:
        p, lo, hi = it["res"]["contraste"]
        pos = posicao(lo, hi)
        contagem[pos] = contagem.get(pos, 0) + 1
        por_inst.setdefault(n, []).append((it["id"], p, pos))
        print("| `%s` | %s | %s | %s | %s |" % (n.split("_")[-1], n.split("_")[1], it["id"],
                                               com_ic(p, lo, hi, 2), pos))
    print()
    for n, rs in por_inst.items():
        ps = [p for _, p, _ in sorted(rs)]
        extra = (", média %s, diferença entre as sementes %s" % (br(np.mean(ps), 2), br(ps[0] - ps[1], 2))
                 if len(ps) == 2 else "")
        print("- `%s`: %s%s." % (n.split("_")[-1], "; ".join("%s %s" % (i, br(p, 2)) for i, p, _ in sorted(rs)), extra))
    if validas:
        inst_pos = {}
        for n, rs in por_inst.items():
            cats = {pos for _, _, pos in rs}
            # An instance whose runs fall on different sides is counted apart.
            inst_pos[n] = cats.pop() if len(cats) == 1 else "dividida entre as sementes"
        if contagem.get("acima de zero", 0) == len(validas):
            frase = "em todas as execuções válidas, a retenção custou mais que a troca"
        else:
            frase = ("execuções com IC acima de zero: %d; contendo zero: %d; abaixo de zero: %d"
                     % (contagem.get("acima de zero", 0), contagem.get("contém zero", 0),
                        contagem.get("abaixo de zero", 0)))
        cont_inst = {}
        for v in inst_pos.values():
            cont_inst[v] = cont_inst.get(v, 0) + 1
        print("\nRedação fixada no plano (seção 6.1): **%s** (%s em %s). "
              "Instâncias por posição do IC: %s."
              % (frase, plural(len(validas), "execução válida", "execuções válidas"),
                 plural(len(por_inst), "instância", "instâncias"),
                 "; ".join("%s: %d" % (k, v) for k, v in sorted(cont_inst.items()))))
        medias = ["%s %s" % (n.split("_")[1], br(np.mean([p for _, p, _ in rs]), 2)) for n, rs in por_inst.items()]
        print("Por tipo, sem IC agregado: %s." % "; ".join(medias))

    # --- E1, secondary ------------------------------------------------------------
    print("\n## E1, secundárias: G em ordem, em `rev-4` e em `rev-13` (%)\n")
    print("Referência do notebook: em ordem, 32,8 (31,4 a 34,3) e 31,7 (30,4 a 33,0); `rev-4`, "
          "5,7 (4,8 a 6,6) e 7,4 (6,5 a 8,4); `rev-13`, −1,4 (−2,3 a −0,5) e −1,4 (−2,3 a −0,4).\n")
    print("| Instância | Execução | Em ordem | `rev-4` | `rev-13` | Posição do IC em `rev-4` | em `rev-13` |")
    print("|---|---|---|---|---|---|---|")
    for n, it in validas:
        by = it["res"]["by"]
        cel = [com_ic(by[c]["G"], by[c]["G_lo"], by[c]["G_hi"]) for c in ("ordered", "rev-4", "rev-13")]
        print("| `%s` | %s | %s | %s | %s |" % (n.split("_")[-1], it["id"], " | ".join(cel),
                                               posicao(by["rev-4"]["G_lo"], by["rev-4"]["G_hi"]),
                                               posicao(by["rev-13"]["G_lo"], by["rev-13"]["G_hi"])))

    print("\n## E1, QP2: contrastes pareados de G entre pontos consecutivos (pontos)\n")
    for n, it in validas:
        print("### `%s`, %s\n" % (n.split("_")[-1], it["id"]))
        for nome, seq, passos, (q, qlo, qhi) in it["res"]["padroes"]:
            inv = [(a, b, d, lo, hi) for a, b, d, lo, hi in passos if lo > 0]
            desc = "; ".join("`%s`→`%s` %s" % (a, b, com_ic(d, lo, hi)) for a, b, d, lo, hi in passos)
            if inv:
                veredito = ("queda líquida de %s entre `%s` e `%s`, interrompida em %s"
                            % (com_ic(q, qlo, qhi), seq[0], seq[-1],
                               ", ".join("`%s`→`%s`" % (a, b) for a, b, *_ in inv)))
            else:
                veredito = ("sem inversão detectada; queda líquida de %s entre `%s` e `%s`"
                            % (com_ic(q, qlo, qhi), seq[0], seq[-1]))
            print("- %s: %s. %s." % (nome.capitalize(), veredito, desc))
        print()

    print("## Alertas (seção 5), relatados e nunca motivo de exclusão\n")
    for n, it in validas:
        w, wc = it["res"]["largura_max"]
        d, dc = it["res"]["deriva_max"]
        print("- `%s` %s: IC de G mais largo, %s pontos em `%s`%s; maior deriva, %s%% em `%s`."
              % (n.split("_")[-1], it["id"], br(w, 2), wc, " (ALERTA: acima de 5,9)" if w > ALERTA_IC else "",
                 br(d), dc))
    for n in sorted(e1):
        vs = [it for it in e1[n] if it["valida"]]
        if len(vs) == 2:
            dif = max((abs(vs[0]["res"]["by"][c]["G"] - vs[1]["res"]["by"][c]["G"]), c) for c in CONDICOES)
            print("- `%s`: maior diferença de G entre as sementes, %s pontos em `%s`%s."
                  % (n.split("_")[-1], br(dif[0], 2), dif[1],
                     " (ALERTA: acima de 5,7)" if dif[0] > ALERTA_SEMENTES else ""))

    print("\n## E1: tabela por condição de cada execução, pelo `analisar-item3.py` sem mudança")
    for n, it in validas:
        ai3.print_run(it["run"], it["res"]["env"], it["res"]["rows"])
        ai3.print_fit(it["run"], it["res"]["rows"])

    # --- E2 -----------------------------------------------------------------------
    print("\n## E2, QP1: Figura 3.a, G das variantes Peek e ZC (%)\n")
    print("Referência do notebook, pelo mesmo cálculo:\n")
    for run in args.ref_e2:
        g = ganhos_e2(os.path.join(RAIZ, run) if not os.path.isabs(run) else run)
        perfil = ler_chaves(os.path.join(RAIZ, run, "ambiente.txt")).get("perfil", "?").split()[0]
        print("- `%s` (%s): Peek %s (média %s); ZC %s (média %s)."
              % (os.path.basename(run), perfil, br(g[("Peek", "median")]), br(g[("Peek", "mean")]),
                 br(g[("ZC", "median")]), br(g[("ZC", "mean")])))
    print("\n| Instância | Execução | Perfil | Peek, mediana | ZC, mediana | Peek, média | ZC, média |")
    print("|---|---|---|---|---|---|---|")
    for n in sorted(e2):
        for it in e2[n]:
            if it["valida"]:
                g = it["g"]
                print("| `%s` | %s | %s | %s | %s | %s | %s |"
                      % (n.split("_")[-1], it["id"], it["perfil"], br(g[("Peek", "median")]),
                         br(g[("ZC", "median")]), br(g[("Peek", "mean")]), br(g[("ZC", "mean")])))
    print()
    for n in sorted(e2):
        med = {}
        for p in ("default", "performance"):
            gs = [it["g"] for it in e2[n] if it["valida"] and it["perfil"] == p]
            if gs:
                med[p] = {k: float(np.median([g[k] for g in gs])) for k in gs[0]}
                med[p]["n"] = len(gs)
        if len(med) == 2:
            partes = []
            for v in ("Peek", "ZC"):
                for e, rot in (("median", "mediana"), ("mean", "média")):
                    k = (v, e)
                    partes.append("%s (%s): padrão %s, performance %s, D = %s"
                                  % (v, rot, br(med["default"][k]), br(med["performance"][k]),
                                     br(med["default"][k] - med["performance"][k])))
            print("- `%s` (%s no padrão, %s no performance): %s."
                  % (n.split("_")[-1], plural(med["default"]["n"], "execução", "execuções"),
                     plural(med["performance"]["n"], "execução", "execuções"), "; ".join(partes)))

    if args.csv and csv_rows:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(csv_rows[0]))
            w.writeheader()
            for r in csv_rows:
                w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
        print("\nCSV: %s" % args.csv)


if __name__ == "__main__":
    main()
