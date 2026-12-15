"""Summarize the Starlink projection (projeto/item3/starlink.csv).

Reads the CSV written by projetar-starlink.py and prints, in pt-BR Markdown,
the distribution of g and f (percent of data segments) by direction and
congestion-control algorithm, for each closing-time hypothesis k found in the
CSV, plus the loss and RTT context. Percentiles are over traces, each trace
weighted once.

With --modelo, it also projects the gain G for each trace from the cost
model of the interleaved runs in variant blocks, by the two readings of the
gap cost (section 6 of the chapter), with the QUIC v1 time kept at its
in-order value:

  per arrival  each preserved frame costs custo2_preservado_ns and each
               arrival above a gap decrypted without a copy costs
               custo2_acima_ns (two-term fit of analisar-item3.py);
  per gap      each preserved frame costs the same, and each gap opened
               (column lacunas_k of the CSV) costs the slope of the fit of
               the VReverso time over the number of holds (one hold = one gap
               with 2 preserved frames and 14 arrivals without a copy),
               minus the cost of its preserved frames.

The fixed cost seen in any disordered flight (intercept of the fit over swaps
and inverted blocks, above the in-order time) is reported apart, as a bound.

Usage: python -I projeto/resumir-starlink.py projeto/item3/starlink.csv
           [--modelo projeto/item3/intercalada.csv]
"""
import argparse
import csv
import sys
from collections import defaultdict

import numpy as np

READINGS = (("chegada", "por chegada"), ("lacuna", "por lacuna"))


def br(x, d=2):
    s = ("%." + str(d) + "f") % x
    return s.replace("-", "−").replace(".", ",")


def pct(values, q):
    return float(np.percentile(np.asarray(values, float), q))


def load(path):
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        for k in r:
            if k not in ("trace", "sentido", "cca", "rtt_fonte"):
                r[k] = float(r[k])
    return rows


def ks_of(rows):
    """Closing-time hypotheses present in the CSV, as strings ("1.0", ...)."""
    return sorted((c[3:] for c in rows[0] if c.startswith("g_k")), key=float)


def context(rows):
    print("Traces: %d. Sentidos: %s." % (len(rows), ", ".join(
        "%s %d" % (s, sum(r["sentido"] == s for r in rows))
        for s in sorted({r["sentido"] for r in rows}))))
    seg = [r["segmentos"] for r in rows]
    print("Segmentos por trace: mediana %s, mínimo %s, máximo %s; total %s."
          % (br(pct(seg, 50), 0), br(min(seg), 0), br(max(seg), 0), br(sum(seg), 0)))
    reord = sum(r["chegadas_reordenadas"] > 0 for r in rows)
    print("Traces com chegadas fora da ordem de envio, sem contar perdas: %d." % reord)
    zero = sum(r["perdidos"] == 0 for r in rows)
    print("Traces sem perda: %d (%s%%)." % (zero, br(100 * zero / len(rows), 1)))
    src = defaultdict(int)
    for r in rows:
        src[r["rtt_fonte"]] += 1
    print("Fonte do RTT: %s." % ", ".join("%s %d" % kv for kv in sorted(src.items())))


def table(rows, key, label):
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r)
    groups["todos"] = rows
    print("\n| %s | Traces | Perda mediana (%%) | Perda p95 (%%) | RTT mediano (ms) "
          "| g mediano (%%) | g p95 (%%) | f mediano (%%) | f p95 (%%) | f máximo (%%) |" % label)
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for name in sorted(groups, key=lambda n: (n == "todos", n)):
        rs = groups[name]
        loss = [r["perda_pct"] for r in rs]
        rtt = [r["rtt_ms"] for r in rs]
        g = [r["g_k1.5"] for r in rs]
        f = [r["f_k1.5"] for r in rs]
        print("| %s | %d | %s | %s | %s | %s | %s | %s | %s | %s |"
              % (name, len(rs), br(pct(loss, 50)), br(pct(loss, 95)), br(pct(rtt, 50), 1),
                 br(pct(g, 50)), br(pct(g, 95)), br(pct(f, 50), 3), br(pct(f, 95), 3),
                 br(max(f), 3)))


def by_k(rows, ks):
    gaps = "lacunas_k" + ks[0] in rows[0]
    print("\n| Sentido | k | g mediano (%) | g p95 (%) | g máximo (%) | f mediano (%) "
          "| f p95 (%) | f máximo (%) | f/g mediano |" + (" Lacunas por 156 datagramas, mediana | p95 |" if gaps else ""))
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|" + ("---:|---:|" if gaps else ""))
    for s in sorted({r["sentido"] for r in rows}) + ["todos"]:
        rs = rows if s == "todos" else [r for r in rows if r["sentido"] == s]
        for k in ks:
            g = [r["g_k" + k] for r in rs]
            f = [r["f_k" + k] for r in rs]
            ratio = [r["f_k" + k] / r["g_k" + k] for r in rs if r["g_k" + k] > 0]
            line = ("| %s | %s | %s | %s | %s | %s | %s | %s | %s |"
                    % (s, br(float(k), 1), br(pct(g, 50)), br(pct(g, 95)), br(max(g)),
                       br(pct(f, 50), 3), br(pct(f, 95), 3), br(max(f), 3),
                       br(pct(ratio, 50), 4) if ratio else "—"))
            if gaps:
                per = [156 * r["lacunas_k" + k] / r["segmentos"] for r in rs]
                line += " %s | %s |" % (br(pct(per, 50), 3), br(pct(per, 95), 3))
            print(line)


def reordering(rows):
    print("\n| Sentido | Traces com reordenação | Chegadas reordenadas por trace, mediana "
          "| Máximo | Fração das chegadas, mediana (%) | Máximo (%) |")
    print("|---|---:|---:|---:|---:|---:|")
    for s in sorted({r["sentido"] for r in rows}):
        rs = [r for r in rows if r["sentido"] == s and r["chegadas_reordenadas"] > 0]
        if not rs:
            print("| %s | 0 | — | — | — | — |" % s)
            continue
        n = [r["chegadas_reordenadas"] for r in rs]
        frac = [100 * r["chegadas_reordenadas"] / r["segmentos"] for r in rs]
        print("| %s | %d | %s | %s | %s | %s |" % (s, len(rs), br(pct(n, 50), 0), br(max(n), 0),
                                                 br(pct(frac, 50), 3), br(max(frac), 3)))
    ccas = defaultdict(int)
    for r in rows:
        if r["chegadas_reordenadas"] > 0:
            ccas["%s, %s" % (r["sentido"], r["cca"])] += 1
    print("Traces com reordenação por sentido e algoritmo: %s."
          % "; ".join("%s %d" % kv for kv in sorted(ccas.items())))


def model(path):
    """Cost model per profile, averaged over the runs in variant blocks."""
    with open(path, newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["metodo"] == "intercalado, variante"]
    out = {}
    for perfil in sorted({r["perfil"] for r in rows}):
        runs = defaultdict(list)
        for r in rows:
            if r["perfil"] == perfil:
                runs[r["rodada"]].append(r)
        cp, ca, event, hole, t3, t1, fixed, packets = [], [], [], [], [], [], [], []
        for rs in runs.values():
            o = [r for r in rs if r["condicao"] == "ordered"][0]
            cp_run = float(o["custo2_preservado_ns"]) / 1e3
            cp.append(cp_run)
            ca.append(float(o["custo2_acima_ns"]) / 1e3)
            t3.append(float(o["t_vr_us"]))
            t1.append(float(o["t_v1_us"]))
            packets.append(float(o["pacotes_vr"]))
            sw = [r for r in rs if r["condicao"].startswith(("swap", "rev"))]
            b, a = np.polyfit([float(r["preservados"]) for r in sw],
                              [float(r["t_vr_us"]) for r in sw], 1)
            fixed.append(a / float(o["t_vr_us"]) - 1)
            hs = [r for r in rs if r["condicao"].startswith("hold-")]
            m = [int(r["condicao"].split("-")[1].split("x")[0]) for r in hs]
            slope, _ = np.polyfit(m, [float(r["t_vr_us"]) for r in hs], 1)
            kept, _ = np.polyfit(m, [float(r["preservados"]) for r in hs], 1)
            event.append(slope)
            hole.append(slope - kept * cp_run)
        out[perfil] = dict(cp=np.mean(cp), ca=np.mean(ca), event=np.mean(event),
                           hole=np.mean(hole), t3=np.mean(t3), t1=np.mean(t1),
                           fixed=np.mean(fixed), packets=packets[0], runs=len(runs),
                           event_runs=event)
    return out


def project(rows, m, k):
    """G per trace by each reading, without and with the fixed cost."""
    out = {name: ([], []) for name, _ in READINGS}
    gaps = "lacunas_k" + k in rows[0]
    for r in rows:
        f, g = r["f_k" + k] / 100, r["g_k" + k] / 100
        copies = m["packets"] * f * m["cp"]
        extra = {"chegada": copies + m["packets"] * (g - f) * m["ca"]}
        if gaps:
            extra["lacuna"] = copies + m["packets"] * r["lacunas_k" + k] / r["segmentos"] * m["hole"]
        for name, e in extra.items():
            out[name][0].append(100 * (m["t1"] / (m["t3"] + e) - 1))
            out[name][1].append(100 * (m["t1"] / (m["t3"] * (1 + m["fixed"]) + e) - 1))
    return {name: v for name, v in out.items() if v[0]}


def groups_of(rows):
    return [("Download", [r for r in rows if r["sentido"] == "dl"]),
            ("Upload", [r for r in rows if r["sentido"] == "ul"]),
            ("Upload, BBRv1", [r for r in rows if r["sentido"] == "ul" and r["cca"] == "bbr1"]),
            ("Todos", rows)]


def projection(rows, models, ks):
    labels = dict(READINGS)
    for perfil, m in models.items():
        g0 = 100 * (m["t1"] / m["t3"] - 1)
        print("\nProjeção de G, perfil %s (%d execuções em blocos por variante): "
              "%s ns por quadro preservado; leitura por chegada, %s ns por chegada acima de "
              "lacuna sem cópia; leitura por lacuna, %s µs por retenção (%s nas execuções), "
              "ou %s µs por lacuna sem os quadros preservados; VReverso em ordem %s µs, "
              "v1 %s µs, G em ordem %s%%, custo fixo %s%%."
              % (perfil, m["runs"], br(1e3 * m["cp"], 0), br(1e3 * m["ca"], 0),
                 br(m["event"], 2), " e ".join(br(x, 2) for x in m["event_runs"]),
                 br(m["hole"], 2), br(m["t3"], 1), br(m["t1"], 1), br(g0, 1),
                 br(100 * m["fixed"], 1)))
        print("\n| Grupo | k | Leitura | G mediano (%) | G p5 (%) | G mínimo (%) "
              "| Com custo fixo: mediano (%) | p5 (%) | mínimo (%) |")
        print("|---|---:|---|---:|---:|---:|---:|---:|---:|")
        for name, rs in groups_of(rows):
            for k in ks:
                for reading, (plain, bound) in project(rs, m, k).items():
                    print("| %s | %s | %s | %s | %s | %s | %s | %s | %s |"
                          % (name, br(float(k), 1), labels[reading], br(pct(plain, 50), 1),
                             br(pct(plain, 5), 1), br(min(plain), 1), br(pct(bound, 50), 1),
                             br(pct(bound, 5), 1), br(min(bound), 1)))
        print("\nk = 1,5, por sentido e algoritmo: G mediano e mínimo (%), sem custo fixo.")
        groups = defaultdict(list)
        for r in rows:
            groups["%s, %s" % (r["sentido"], r["cca"])].append(r)
        for reading, label in READINGS:
            parts = []
            for name, rs in sorted(groups.items()):
                res = project(rs, m, "1.5")
                if reading in res:
                    parts.append("%s %s e %s" % (name, br(pct(res[reading][0], 50), 1),
                                                 br(min(res[reading][0]), 1)))
            if parts:
                print("Leitura %s: %s." % (label, "; ".join(parts)))
        if "lacunas_k1.5" in rows[0]:
            more = sum(1 for r in rows
                       if (r["g_k1.5"] - r["f_k1.5"]) * m["ca"] > r["f_k1.5"] * m["cp"])
            more_gap = sum(1 for r in rows
                           if 100 * r["lacunas_k1.5"] / r["segmentos"] * m["hole"]
                           > r["f_k1.5"] * m["cp"])
            print("k = 1,5: traces em que o custo associado às lacunas supera o das cópias: "
                  "%d pela leitura por chegada e %d pela leitura por lacuna, de %d."
                  % (more, more_gap, len(rows)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv")
    ap.add_argument("--modelo", help="intercalada.csv from analisar-item3.py")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    rows = load(args.csv)
    ks = ks_of(rows)
    context(rows)
    by_k(rows, ks)
    reordering(rows)
    print("\nPor sentido e algoritmo, k = 1,5:")
    table(rows, lambda r: "%s, %s" % (r["sentido"], r["cca"]), "Sentido e algoritmo")
    if args.modelo:
        projection(rows, model(args.modelo), ks)


if __name__ == "__main__":
    main()
