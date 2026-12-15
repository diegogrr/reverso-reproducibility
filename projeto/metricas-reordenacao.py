#!/usr/bin/env python3
"""Reordering metrics of RFC 4737 and RFC 5236 for the item 3 arrival orders.

Rebuilds the arrival order of each condition exactly as pilot.rs does
(Order::apply on a flight of N datagrams), checks it against the validation
counts of the harness (arrivals above the gap and preserved frames, from
intercalada.csv, through the receiver rule of projetar-starlink.py), and
prints, per condition, in pt-BR Markdown:

  R   ratio of reordered packets, RFC 4737 section 4.1: a packet is
      reordered when its sequence number is below NextExp
  e   reordering extent of each reordered packet, RFC 4737 section 4.2:
      i - j for the smallest j with s[j] > s[i]; the table gives the maximum
  B   occupancy of the hypothetical reorder buffer after each arrival,
      RFC 5236 sections 3.7 to 3.11; the table gives 1 - RBD[0] (share of
      arrivals after which the buffer holds a packet), the mean and the
      maximum

For these orders the gaps never overlap, so 1 - RBD[0] equals g, the share of
arrivals above the contiguous offset; the script asserts it.

Usage: python -I projeto/metricas-reordenacao.py projeto/item3/intercalada.csv
"""
import argparse
import csv
import importlib.util
import os
import sys


def receiver_rule():
    """apply_rule() of projetar-starlink.py, the rule of RecvBuf::not_in_order."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "projetar-starlink.py")
    spec = importlib.util.spec_from_file_location("projetar_starlink", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.apply_rule, mod.FRAME


def arrival(spec, n):
    """Order::apply of pilot.rs: sequence numbers 0..n-1 in arrival order."""
    flight = list(range(n))
    if spec == "ordered":
        return flight
    if spec.startswith("rev-"):
        b = int(spec[4:])
        return [s for i in range(0, n, b) for s in reversed(flight[i:i + b])]
    if spec.startswith("swap-"):
        count, hold = int(spec[5:]), 1
    elif spec.startswith("hold-"):
        m, d = spec[5:].split("x")
        count, hold = int(m), int(d)
    else:
        raise ValueError(spec)
    window = hold + 1
    assert count * window <= n, spec
    for j in range(count):
        lo, hi = j * n // count, (j + 1) * n // count
        start = lo + (hi - lo - window) // 2
        w = flight[start:start + window]
        flight[start:start + window] = w[1:] + w[:1]      # rotate_left(1)
    return flight


def rfc4737(order):
    """Reordered packets (s < NextExp) and the extent of each one."""
    next_exp, extents = 0, []
    for i, s in enumerate(order):
        if s >= next_exp:
            next_exp = s + 1
        else:
            j = next(j for j in range(i) if order[j] > s)
            extents.append(i - j)
    return extents


def rfc5236(order):
    """Reorder buffer occupancy after each arrival (no loss, no duplicates)."""
    expected, buffer, occupancy = 0, set(), []
    for s in order:
        if s == expected:
            expected += 1
            while expected in buffer:
                buffer.remove(expected)
                expected += 1
        else:
            assert s > expected, "late or duplicate packet"
            buffer.add(s)
        occupancy.append(len(buffer))
    return occupancy


def br(x, d=1):
    return ("%." + str(d) + "f") % x if isinstance(x, float) else str(x)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("contagens", help="intercalada.csv, for the validation counts")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    apply_rule, frame = receiver_rule()
    counts = {}
    with open(args.contagens, newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            counts.setdefault(r["condicao"], (int(r["pacotes_vr"]), int(r["chegadas_acima"]),
                                              int(r["preservados"])))
    print("| Condição | g (%) | f (%) | R, RFC 4737 (%) | Reordenados | e máximo "
          "| 1 − RBD[0], RFC 5236 (%) | Ocupação média | Ocupação máxima |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for cond, (n, above_ref, saved_ref) in counts.items():
        order = arrival(cond, n)
        assert sorted(order) == list(range(n))
        above, saved, _ = apply_rule(s * frame for s in order)
        assert (above, saved) == (above_ref, saved_ref), (cond, above, saved, above_ref, saved_ref)
        extents = rfc4737(order)
        occupancy = rfc5236(order)
        busy = sum(1 for b in occupancy if b > 0)
        assert busy == above, (cond, busy, above)
        print("| %s | %s | %s | %s | %d | %s | %s | %s | %d |"
              % (cond, br(100 * above / n).replace(".", ","), br(100 * saved / n).replace(".", ","),
                 br(100 * len(extents) / n).replace(".", ","), len(extents),
                 max(extents) if extents else "—",
                 br(100 * busy / n).replace(".", ","),
                 br(sum(occupancy) / n, 2).replace(".", ","), max(occupancy)))
    print("\nOrdens reconstruídas como em pilot.rs e conferidas com as contagens da validação "
          "(chegadas acima da lacuna e quadros preservados) em todas as condições; "
          "1 − RBD[0] = g em todas.")


if __name__ == "__main__":
    main()
