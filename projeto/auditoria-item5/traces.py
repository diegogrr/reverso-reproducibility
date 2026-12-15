"""Read-only, independent audit of projected arrival order. Python, NumPy, PyArrow.

python projeto/auditoria-item5/traces.py PATH_TO_DATASET [--counts derived.csv]
The directory contains tcp/, not just the per-run directories.
"""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.csv as pc

ROOT = Path(__file__).resolve().parents[2]
ITEM = ROOT / "projeto/item3"
KS = ("1.0", "1.5", "2.0", "4.0")


def batch(path, types):
    return pc.read_csv(path, convert_options=pc.ConvertOptions(
        include_columns=list(types), column_types=types))


def counts(order):
    # For fixed 1298-byte frames, a saved copy is unnecessary above a hole
    # iff the two immediate predecessors were received in increasing order
    # before this frame. Use ranks rather than the project's run-length map.
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    above = rank < np.maximum.accumulate(rank)
    saved = above.copy()
    increasing = rank[:-1] < rank[1:]
    saved[2:] &= ~(increasing[:-1] & increasing[1:])
    opened = int(order[0] > 0) + int(np.sum(order[1:] > np.maximum.accumulate(order[:-1]) + 1))
    return int(above.sum()), int(saved.sum()), opened


def costs():
    with (ITEM / "intercalada.csv").open(encoding="utf8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["perfil"] == "performance"
                and r["metodo"] == "intercalado, variante" and r["condicao"] == "ordered"]
    assert len(rows) == 2
    for r in rows:
        env = (ROOT / "resultados" / r["rodada"] / "ambiente.txt").read_text(encoding="utf8")
        assert "Ryzen 5 5500U" in env and "exit_status: 0" in env
        print(r["rodada"])
    return np.mean([[float(r[k]) for k in ("t_v1_us", "t_vr_us", "custo2_preservado_ns",
                                           "custo2_acima_ns")] for r in rows], axis=0)


def audit(base, row, rng):
    file = base / row["trace"].replace(chr(92), "/")
    ts = pa.timestamp("ns", tz="UTC")
    a = batch(file, {"seq": pa.int64(), "ts_sent": ts, "ts_rcvd": ts, "lost": pa.bool_()})
    n = len(a)
    seq = a["seq"].to_numpy()
    idx = np.argsort(seq, kind="stable")
    assert np.array_equal(seq[idx], np.arange(n)) and int(row["segmentos"]) == n
    sent, recv = [a[k].cast(pa.int64()).fill_null(0).to_numpy()[idx]
                  for k in ("ts_sent", "ts_rcvd")]
    lost = a["lost"].to_numpy()[idx]
    assert np.array_equal(recv == 0, lost) and lost.sum() == int(row["perdidos"])
    info = batch(str(file).replace(".packets.csv", ".csv"), {"RTT": pa.float64()})
    rtt = np.nanmedian(info["RTT"].to_numpy())
    assert abs(rtt - float(row["rtt_ms"])) < 0.000006
    observed = np.flatnonzero(~lost)
    assert (sent % 1000 == 0).all() and (recv % 1000 == 0).all()
    # Convert exactly representable epoch microseconds, not epoch nanoseconds
    # (which exceed 2**53). The source timestamps have microsecond resolution.
    sent, recv = sent // 1000, recv // 1000
    times = np.sort(recv[observed])
    tie = np.diff(times) == 0
    tied = int(np.count_nonzero(np.r_[False, tie] | np.r_[tie, False]))
    diffs = []
    for k in KS:
        # Same time scale and tie rule as the paper's generator.
        t = recv / 1e6
        t[lost] = sent[lost] / 1e6 + float(k) * rtt / 1000
        order = np.argsort(t, kind="stable")
        g, f, gaps = counts(order)
        if (abs(100*g/n - float(row["g_k"+k])) > 0.00000501 or
                abs(100*f/n - float(row["f_k"+k])) > 0.00000501 or
                gaps != int(row["lacunas_k"+k])):
            diffs.append(k)
        if k == "1.5":
            # Randomize only the relative order of identical observed timestamps.
            # Keep the ranks of all imputed events unchanged.
            alt = order.copy()
            alt[~lost[order]] = observed[np.lexsort((rng.random(len(observed)), recv[observed]))]
            ga, fa, _ = counts(alt)
            # Find runs of consecutive offsets in arrival order, all above a gap.
            # A run of this kind need not consist of all arrivals over that gap.
            rank = np.empty_like(order)
            rank[order] = np.arange(n)
            above = (rank < np.maximum.accumulate(rank))[order]
            cut = (~above[:-1]) | (~above[1:]) | (np.diff(order) != 1)
            lengths = np.diff(np.r_[0, np.flatnonzero(cut)+1, n])
            long_count = lengths[lengths > 30].sum()
            primary = (g, f, gaps, ga, fa, long_count)
    return (n, len(observed), tied, *primary), diffs


def main(base, output=None):
    print("NumPy", np.__version__, "PyArrow", pa.__version__)
    v1, vr, cp, ca = costs()
    rng = np.random.default_rng(20261213)
    records, issues = [], []
    with (ITEM / "starlink.csv").open(encoding="utf8") as fh:
        for i, row in enumerate(csv.DictReader(fh), 1):
            result, diffs = audit(base, row, rng)
            records.append(result)
            if diffs:
                issues.append((row["trace"], diffs))
            if i % 400 == 0:
                print(i, "processed", flush=True)
    n, received, tied, g, f, openings, ga, fa, long_count = np.asarray(records).T
    print("trace count, rows, differences by trace and k", len(n), n.sum(), len(issues), issues[:5])
    print("tied observed rows, total observed, traces with ties", tied.sum(), received.sum(), (tied > 0).sum())
    print("above per opening, median, >30", np.median(g/openings), (g > 30*openings).sum())
    print("traces with a run >30, arrivals in these runs, all above",
          (long_count > 0).sum(), long_count.sum(), g.sum())
    for label, a, b in [("seq", g, f), ("stress", ga, fa)]:
        gain = 100 * (v1/(vr + 0.156*(cp*b + ca*(a-b))/n) - 1)
        print(label, "medians g%, f%, G%", np.median(100*a/n), np.median(100*b/n), np.median(gain))
    if issues:
        raise ValueError("Review differing traces before reporting")
    if output:
        with output.open("x", newline="", encoding="utf8") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(("trace", "n", "observed", "tied", "above", "saved", "openings",
                             "above_shuffle", "saved_shuffle", "long_count"))
            with (ITEM / "starlink.csv").open(encoding="utf8") as ref:
                for row, counts_row in zip(csv.DictReader(ref), records, strict=True):
                    writer.writerow((row["trace"].replace(chr(92), "/"), *counts_row))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--counts", type=Path)
    args = parser.parse_args()
    main(args.base, args.counts)
