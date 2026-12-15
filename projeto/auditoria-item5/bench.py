"""Recalculate descriptive checks from raw samples, without project imports or writes.

python -B projeto/auditoria-item5/bench.py
"""
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "resultados"
LOG = RES / "bateria-trilha-b_20261208T234920Z/execucoes.tsv"
CPU = "Ryzen 5 5500U"
REVS = ["rev-" + str(k) for k in (2, 4, 5, 6, 8, 12, 13, 26)]
DIST = np.array([4, 8, 16, 24, 30])
VR = "VReverso"


def check(run, cpu=CPU):
    env = (run / "ambiente.txt").read_text(encoding="utf8")
    assert cpu in env and "exit_status: 0" in env and "afa5481" in env
    print(run.name)
    return env


def criterion(parent, c):
    times, widths = [], []
    for v in ("Quic_V1_Recv_path", "Quic_V3_Recv_Path"):
        record = json.loads((parent / v / c / "new/sample.json").read_text())
        t = np.asarray(record["times"]) / np.asarray(record["iters"])
        assert len(t) == 5000
        times.append(np.median(t))
        widths.append(times[-1] / np.sort(t)[len(t)//100])
    return 100*(times[0]/times[1]-1), 100*(1-times[1]/times[0]), np.array(widths)


def fig3b():
    run = RES / "quic_benchmarks_default_20261103T192848Z"
    check(run)
    base = run / "criterion/Quiche_Recv_path"
    sizes = sorted(int(p.name) for p in (base / "Quic_V3_Recv_Path").iterdir()
                   if p.name.isdigit())
    reductions = np.array([criterion(base, str(s))[1] for s in sizes])
    print("size, reduction %", list(zip(sizes, reductions.round(2).tolist())))
    print("all, omit warm-up, omit warm-up and sizes >65532",
          reductions.mean(), reductions[1:].mean(), reductions[1:][np.array(sizes[1:]) <= 65532].mean())


def raw(run):
    # Check the pilot of this run before reading its timed samples.
    pilot = {}
    for line in (run / "bench.log").read_text(encoding="utf8").splitlines():
        if line.startswith("PILOT "):
            x = dict(e.split("=") for e in line.split()[1:])
            assert x["verified_bytes"] == x["size"] == "202500"
            if x["protocol"] == VR:
                assert x["saved"] == x["model_saved"] == x["restored"]
                assert x["packets"] == "156" and x["boundary"] == "3"
                pilot[x["condition"]] = (int(x["saved"]), int(x["gap"]))
            else:
                assert x["packets"] == "155"
    data = defaultdict(list)
    with (run / "amostras.csv").open(encoding="utf8") as fh:
        for i, _, rep, c, v, t in list_csv(fh):
            series = data[c, v]
            assert rep == "0" and int(i) == len(series)
            series.append(int(t))
    assert len(data) == 2 * len(pilot)
    assert len({len(x) for x in data.values()}) == 1
    med = {k: np.median(x[100:]) for k, x in data.items()}
    gain = {c: 100*(med[c, "v1"]/med[c, VR]-1) for c in pilot}
    delta = {c: 100*(med[c, VR]/med["ordered", VR]-1) for c in pilot}
    return pilot, med, gain, delta


def paired_boot(runs):
    # Independent random stream. Re-draw 50-round blocks for every occurrence
    # of every selected execution and pair all three conditions within it.
    rng = np.random.default_rng(20261213)
    names = ["ordered", "hold-4x4", "hold-4x30"]
    data = []
    for run in runs:
        cols = {c: [] for c in names}
        with (run / "amostras.csv").open(encoding="utf8") as fh:
            for i, _, _, c, v, t in list_csv(fh):
                if c in cols and v == VR and int(i) >= 100:
                    cols[c].append(int(t))
        data.append(np.array(list(cols.values())).reshape(3, 58, 50))
    x = np.array(data)
    n = len(runs)
    statistics = []
    for _ in range(100):
        pick = rng.integers(n, size=(20, n, 1))
        blocks = rng.integers(58, size=(20, n, 58))
        v = x.transpose(0, 2, 1, 3)[pick, blocks]
        ref, short, long = np.median(v, axis=(2, 4)).transpose(2, 0, 1)
        statistics.extend((100*(long-short)/ref).mean(axis=1))
    print("dVR d=30 minus d=4, bootstrap 95% pp", np.percentile(statistics, [2.5, 97.5]))


def list_csv(fh):
    rows = csv.reader(fh)
    assert next(rows) == "rodada,posicao,repeticao,condicao,variante,ns".split(",")
    return rows


def cross(f, y):
    for i in range(1, len(f)):
        if y[i-1] > 0 >= y[i]:
            return f[i-1] + (f[i]-f[i-1])*y[i-1]/(y[i-1]-y[i])
    return np.nan


def evaluate(group, old, profile):
    print(profile, "B2", len(group))
    f = [100*group[0][0][c][0]/156 for c in REVS]
    y = np.array([[g[c] for c in REVS] for _, _, g, _ in group])
    print("f, mean G, positive counts", f, y.mean(0), (y > 0).sum(0))
    print("crossing", cross(f, y.mean(0)), "leave-one-out",
          [round(cross(f, np.delete(y, i, 0).mean(0)), 4) for i in range(len(y))])
    print("swap-8 minus swap-3, G (pp)", [round(g["swap-8"]-g["swap-3"], 4)
                                             for _, _, g, _ in group])
    print("hold-4x16 minus swap-8, dVR (pp)", np.mean([d["hold-4x16"]-d["swap-8"]
                                                        for _, _, _, d in group]))
    for name, runs in [("06/12", old), ("08/12", group)]:
        means = {c: np.mean([g[c] for _, _, g, _ in runs])
                 for c, (s, _) in runs[0][0].items() if 1.6 <= 100*s/156 <= 11}
        print(name, "DPI by condition", {c: round(float(x), 3) for c, x in means.items()})
    beta = []
    for p, m, _, _ in old:
        X = [[1, s, a-s] for s, a in p.values()]
        beta.append(np.linalg.lstsq(X, [m[c, VR] for c in p], rcond=None)[0][2])
    # Prediction for previously untested distances relative to d=16 in the same run.
    # In these contrasts both the allocation count and the gap count are constant.
    pred = np.mean(beta) * 4 * (DIST-16)
    holds = [f"hold-4x{d}" for d in DIST]
    for p, _, _, _ in group:
        assert [p[c] for c in holds] == [(8, 4*d) for d in DIST]
    u = np.array([[m[c, VR] for c in holds] for _, m, _, _ in group])
    obs = u - u[:, [2]]
    dv = np.array([[d[c] for c in holds] for _, _, _, d in group])
    print("mean dVR, paired d=30 minus 4 (pp)", dv.mean(0), dv[:, -1]-dv[:, 0])
    print("slope ns, predicted and observed contrasts ns", np.mean(beta), pred, obs.mean(0))
    for name, fit in [("per arrival", pred), ("per gap", 0)]:
        err = np.abs(obs-fit)[:, DIST != 16] / 1000
        print(name, "MAE us, run-wise MAE", err.mean(), err.mean(1))


def main():
    print(CPU, "NumPy", np.__version__)
    fig3b()
    groups, hashes, paths = defaultdict(list), defaultdict(set), defaultdict(list)
    flagged = 0
    with LOG.open(encoding="utf8") as fh:
        for line in csv.DictReader(fh, delimiter="\t"):
            block, profile, _ = line["id"].split("-")
            if block not in ("B1", "B2"):
                continue
            run = RES / line["pasta"]
            env = check(run)
            digest = re.search(r"(?m)^([0-9a-f]{64}) +/opt/quiceh/target/", env)[1]
            hashes[profile].add(digest)
            if block == "B1":
                for c in ("ordered", "swap-17", "hold-8x16", "rev-4", "rev-13"):
                    g, _, w = criterion(run/"criterion/Item3_Recv_path", c)
                    flagged += int((w > 1.07).sum())
                    print(c, "G%, widths v1/VR", round(g, 2), w.round(5))
            else:
                assert "rodadas: 3000" in env and "agrupamento: variante" in env
                paths[profile].append(run)
                groups[profile].append(raw(run))
    print("B1 flagged", flagged, "binary hashes by profile", hashes)
    for profile, group in groups.items():
        assert len(hashes[profile]) == 1
        old = []
        for run in sorted(RES.glob(f"quic_item3_{profile}_interleaved-s[12]_20261207T*")):
            assert "agrupamento: variante" in check(run)
            old.append(raw(run))
        assert len(old) == 2
        evaluate(group, old, profile)
        paired_boot(paths[profile])
    for run in sorted((ROOT/"resultados-aws").glob("m7a.large_*/quic_item3_*_interleaved-s[12]_*")):
        check(run, "EPYC 9R14")
        aws = (run/"ambiente-aws.txt").read_text(encoding="utf8")
        zone = run.parent.name.split("_")[1]
        assert "tipo: m7a.large" in aws and "zona: " + zone in aws
        _, _, g, d = raw(run)
        print("EPYC 9R14 m7a.large", zone, "G rev-13 and dVR contrast", g["rev-13"],
              d["hold-4x16"] - d["swap-8"])


if __name__ == "__main__":
    main()
