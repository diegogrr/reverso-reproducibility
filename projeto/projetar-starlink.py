#!/usr/bin/env python3
"""Projects the receiver copy rule of quiceh onto the Starlink TCP traces.

Cech, Mohan and Ott (2026) publish, per TCP run, a packets.csv with one row
per data segment: seq (send order), ts_sent, ts_rcvd, owd_ms, size, lost.
Each segment stands for one QUIC datagram carrying FRAME bytes of a single
stream, at offset seq * FRAME. Received segments arrive at ts_rcvd. A lost
segment opens a gap that closes when its data arrive again; the CSV holds the
retransmissions as rows of their own, with nothing linking them to the loss,
so the closing arrival is placed at ts_sent + k * RTT, k in KS, RTT being the
median smoothed RTT of the run's tcp_info file (twice the median one-way
delay when that file is missing). k = 4 stands for a retransmission timeout. The retransmission rows themselves count
as new in-order data, a small overcount (one row per loss).

For every arrival the script applies the rule of RecvBuf::not_in_order at
quiceh afa5481 (the same as pilot.rs, model_saved) and reports, per run:

  g  share of arrivals above the contiguous offset (copied under the rule of
     the paper, section 7.2)
  f  share preserved under the rule of the code (copied, then restored)
  lacunas  gaps opened: arrivals past the highest byte received so far,
     one per loss burst or reordering hole (the per-gap reading of the
     cost model counts these)

plus the loss rate, the number of loss bursts and the arrivals above a gap
caused by reordering alone (losses left out).

Usage: python -I projetar-starlink.py [--jobs N] [--nice] --csv out.csv <tcp dir>...
       each <tcp dir> is a run folder or a folder of run folders; --nice
       lowers the priority of the run and of its workers.
"""
import argparse
import csv
import glob
import os
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime

FRAME = 1298        # stream bytes per 1350-byte VReverso datagram (pilot)
RUN_SAFE_LEN = 1310  # MAX_STREAM_FRAME_LENGTH, quiceh/src/stream/recv_buf.rs
KS = (1.0, 1.5, 2.0, 4.0)

_bases = {}


def parse_ts(s):
    """ISO 8601 with Z or +hh:mm, to epoch seconds. Caches the minute."""
    if not s:
        return None
    if s.endswith("Z"):
        body, tz = s[:-1], "+00:00"
    else:
        body, tz = s[:-6], s[-6:]
    prefix, sec = body[:17], body[17:]
    base = _bases.get((prefix, tz))
    if base is None:
        base = datetime.fromisoformat(prefix + "00" + tz).timestamp()
        _bases[(prefix, tz)] = base
    return base + float(sec)


def apply_rule(offsets):
    """offsets in arrival order -> (arrivals above the gap, preserved, gaps opened)."""
    contiguous = 0
    highest = 0     # end of the highest byte received so far
    runs = {}       # end offset of a run above the gap -> its length
    pending = set()
    above = saved = opened = 0
    for off in offsets:
        if off > highest:
            opened += 1
        highest = max(highest, off + FRAME)
        if off > contiguous:
            above += 1
            run = runs.pop(off, None)
            if run is None or run <= RUN_SAFE_LEN:
                saved += 1
            runs[off + FRAME] = (run or 0) + FRAME
        pending.add(off)
        while contiguous in pending:
            pending.remove(contiguous)
            contiguous += FRAME
    return above, saved, opened


def median_rtt_ms(run_dir, packets_csv):
    info = packets_csv.replace(".packets.csv", ".csv")
    try:
        with open(info, newline="") as fh:
            rtts = [float(r["RTT"]) for r in csv.DictReader(fh) if r["RTT"]]
        if rtts:
            return statistics.median(rtts), "tcp_info"
    except (OSError, KeyError, ValueError):
        pass
    return None, None


def project(packets_csv):
    rows = []
    with open(packets_csv, newline="") as fh:
        for r in csv.DictReader(fh):
            rows.append((int(r["seq"]), parse_ts(r["ts_sent"]),
                         parse_ts(r["ts_rcvd"]), r["lost"] == "true",
                         float(r["owd_ms"]) if r["owd_ms"] else None))
    rows.sort()
    n = len(rows)
    assert [r[0] for r in rows] == list(range(n)), packets_csv
    run_dir = os.path.dirname(packets_csv)
    rtt, source = median_rtt_ms(run_dir, packets_csv)
    if rtt is None:
        owds = [r[4] for r in rows if r[4] is not None]
        rtt, source = 2 * statistics.median(owds), "2 x owd"
    lost = [r for r in rows if r[3]]
    bursts = sum(1 for i, r in enumerate(rows)
                 if r[3] and (i == 0 or not rows[i - 1][3]))
    received = sorted((r[2], r[0]) for r in rows if not r[3])
    # Reordering alone: received arrivals above the next expected segment,
    # with lost segments treated as never expected.
    lost_set = {r[0] for r in lost}
    nxt, seen, reord = 0, set(), 0
    for _, s in received:
        seen.add(s)
        reord += s > nxt
        while nxt in seen or nxt in lost_set:
            nxt += 1
    out = {
        "trace": os.path.relpath(packets_csv, os.path.dirname(os.path.dirname(run_dir))),
        "sentido": "dl" if "_dl" in os.path.basename(run_dir) else "ul",
        "cca": os.path.basename(packets_csv).split("_")[2],
        "segmentos": n,
        "perdidos": len(lost),
        "rajadas_de_perda": bursts,
        "perda_pct": 100 * len(lost) / n,
        "chegadas_reordenadas": reord,
        "rtt_ms": rtt,
        "rtt_fonte": source,
    }
    for k in KS:
        events = received + [(r[1] + k * rtt / 1e3, r[0]) for r in lost]
        events.sort()
        above, saved, opened = apply_rule(s * FRAME for _, s in events)
        out["g_k%s" % k] = 100 * above / n
        out["f_k%s" % k] = 100 * saved / n
        out["lacunas_k%s" % k] = opened
    return out


def find(paths):
    files = []
    for p in paths:
        files += glob.glob(os.path.join(p, "tcp_*.packets.csv"))
        files += glob.glob(os.path.join(p, "*", "tcp_*.packets.csv"))
    return sorted(set(files))


def lower_priority():
    """Below-normal priority; the worker processes inherit it."""
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x00004000)
    else:
        os.nice(10)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--nice", action="store_true")
    ap.add_argument("paths", nargs="+")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.nice:
        lower_priority()
    files = find(args.paths)
    print("%d traces" % len(files))
    with ProcessPoolExecutor(args.jobs) as ex:
        results = list(ex.map(project, files, chunksize=4))
    with open(args.csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(results[0]))
        w.writeheader()
        for r in results:
            w.writerow({k: (round(v, 5) if isinstance(v, float) else v)
                        for k, v in r.items()})
    print("CSV: %s" % args.csv)


if __name__ == "__main__":
    main()
