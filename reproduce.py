"""Rebuild the scientific outputs from archived measurements. No network calls."""
import argparse
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parent
P = ROOT / "projeto"
R = ROOT / "resultados"
A = ROOT / "resultados-aws"
B = R / "bateria-trilha-b_20261208T234920Z"
D = R / "diagnostico-3a_20261209T031835Z"
PIN = "afa5481451330460b3a4450b957b377d1573d44a"


def require(ok, where):
    if not ok:
        raise ValueError(f"Check failed: {where}")


def rows(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t" if path.suffix == ".tsv" else ","))


def digest(path):
    # Git for Windows may check out text files as CRLF.
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def verify():
    entries = (ROOT / "SHA256SUMS").read_text(encoding="utf8").splitlines()
    for entry in entries:
        expected, name = entry.split("  ", 1)
        p = (ROOT / name).resolve()
        require(p.is_relative_to(ROOT) and p.is_file() and digest(p) == expected, name)
    print(f"Verified {len(entries)} files (SHA-256 with LF).")
    sources = {digest(f) for f in (P / "docker").rglob("*") if f.suffix in (".rs", ".patch")}
    for base, pattern, n, cpu in [(R, "*/ambiente.txt", 58, "Ryzen 5 5500U"),
                                  (A, "*/*/ambiente.txt", 24, "EPYC 9R14")]:
        runs = [p for p in base.glob(pattern) if p.parent not in (D, B)]
        require(len(runs) == n, base)
        for env in runs:
            s = env.read_text(encoding="utf8")
            require(all(t in s for t in (cpu, PIN, "exit_status: 0")), env)
            for sha in re.findall(r"(?m)^([0-9a-f]{64}) +\S+\.(?:rs|patch)$", s):
                require(sha in sources, f"{env}: source hash {sha}")
        print(f"{n} completed runs on AMD {cpu}.")
    # Recover the two Criterion point estimates used in the comparison.
    samples = 0
    for base in (R, A):
        for p in base.rglob("new/sample.json"):
            sample = json.loads(p.read_bytes())
            est = json.loads(p.with_name("estimates.json").read_bytes())
            times = np.array(sample["times"]) / np.array(sample["iters"])
            for k, t in (("median", np.median(times)), ("mean", np.mean(times))):
                require(math.isclose(t, est[k]["point_estimate"], rel_tol=1e-9), f"{k}: {p}")
            samples += 1
    require(samples > 0, "Criterion samples")
    print(f"Verified means and medians from {samples} Criterion sample files.")


def compare(old, new):
    a, b = rows(old), rows(new)
    require(len(a) == len(b) and len(a) > 0, old)
    for i, (x, y) in enumerate(zip(a, b), 2):
        require(x.keys() == y.keys(), f"Columns of {old}")
        for k, v in x.items():
            if v != y[k]:
                try:
                    ok = math.isclose(float(v), float(y[k]), rel_tol=1e-9, abs_tol=1e-9)
                except (ValueError, TypeError):
                    ok = False
                require(ok, f"{old.name}:{i} {k}: {v} vs {y[k]}")
    print(f"Matched {len(a)} rows of {old.name}.", flush=True)


def scenarios(out):
    traces = rows(P / "item3/starlink.csv")
    record = rows(P / "auditoria-item5/trace-counts.csv")
    require(len(record) == len(traces) == 1744, "trace count")
    for s, r in zip(traces, record):
        n = int(r["n"])
        require(s["trace"].replace("\\", "/") == r["trace"] and n == int(s["segmentos"]), r["trace"])
        require(n - int(r["observed"]) == int(s["perdidos"]), r["trace"])
        for key, col in [("f", "saved"), ("g", "above")]:
            require(abs(100 * int(r[col]) / n - float(s[key + "_k1.5"])) < 0.00000501, r["trace"])
        require(int(s["lacunas_k1.5"]) == int(r["openings"]), r["trace"])
    n, obs, ties, g, f, gaps, ga, fa, long = np.array([
        [int(r[k]) for k in ("n", "observed", "tied", "above", "saved", "openings",
                             "above_shuffle", "saved_shuffle", "long_count")] for r in record]).T
    base = [r for r in rows(out / "intercalada.csv") if r["metodo"] == "intercalado, variante"]
    ordered = [r for r in base if r["condicao"] == "ordered" and r["perfil"] == "performance"]
    require(len(ordered) == 2, "Starlink cost model")
    t1, vr, cp, ca = np.mean([[float(r[k]) for k in ("t_v1_us", "t_vr_us", "custo2_preservado_ns",
                                                  "custo2_acima_ns")] for r in ordered], axis=0)
    lines = ["AMD Ryzen 5 5500U, 06/12, blocks by variant",
             f"Above 30 arrivals per opening: {(g > 30*gaps).sum()}/{len(g)}",
             f"Long sequences: {100*long.sum()/g.sum():.2f}% of arrivals above gaps",
             f"Tied timestamps: {100*ties.sum()/obs.sum():.2f}% of observed arrivals"]
    for label, a, b in [("send order", g, f), ("shuffled", ga, fa)]:
        gain = 100 * (t1/(vr + 0.156*(cp*b + ca*(a-b))/n) - 1)
        lines.append(f"Starlink {label}: median f {np.median(100*b/n):.2f}%, median G {np.median(gain):.2f}%")
    for profile in ("performance", "default"):
        groups = {}
        for r in base:
            if r["perfil"] == profile and 1.61 <= float(r["f"]) <= 10.64:
                groups.setdefault(r["condicao"], []).append(float(r["G"]))
        require(len(groups) == 5 and all(len(v) == 2 for v in groups.values()), "DPI")
        means = list(map(np.mean, groups.values()))
        lines.append(f"DPI {profile} G: {min(means):.1f}% to {max(means):.1f}% ({', '.join(groups)})")
    print("\n".join(lines))
    (out / "scenarios.txt").write_text("\n".join(lines) + "\n", encoding="utf8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify-only", action="store_true", help="Check files, environments and Criterion estimates")
    ap.add_argument("--traces", type=Path, help="Also check original TCP data under PATH/tcp, requires PyArrow")
    args = ap.parse_args()
    print("Python", sys.version.split()[0], "NumPy", np.__version__, flush=True)
    verify()
    if args.verify_only:
        return
    folder = ROOT / "audit-output"
    folder.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=folder))
    print("Reports:", out, flush=True)

    def run(report, script, *params, **env):
        print(f"  {report}", flush=True)
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", P / (script + ".py"), *params]
        with (out / report).open("wb") as log:
            subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, **env), stdout=log, check=True)

    for profile in ("performance", "default"):
        chosen = [R / row["pasta"] for folder in (B, D) for row in rows(folder / "execucoes.tsv")
                  if row["id"].startswith(("B3-" + profile, "L-" + profile)) and row["status"] == "0"]
        require(len(chosen) == 6, profile)
        run(f"window-{profile}.txt", "analisar-figura3a", "--mediana", *chosen)
    run("contention.txt", "analisar-figura3a", "--bateria", D)
    early = sorted(p for p in R.iterdir() if any(t in p.name for t in ("_202608", "_202611", "_control_")))
    require(len(early) == 9, "August, November and read controls")
    run("baseline.txt", "analisar-criterion", *early)
    for name in ("intercalada", "serie"):
        ref = P / "item3" / (name + ".csv")
        runs = [R / run_id for run_id in dict.fromkeys(r["rodada"] for r in rows(ref))]
        run(name + ".txt", "analisar-item3", "--csv", out / ref.name, *runs)
        compare(ref, out / ref.name)
        if name == "intercalada":
            interleaved = runs
    inter = out / "intercalada.csv"
    run("estimators.txt", "conferir-item3", "--contagens", inter, "--serie", out / "serie.csv", *interleaved)
    run("metrics.txt", "metricas-reordenacao", inter)
    run("battery.md", "analisar-trilha-b", "--csv", out / "trilha-b.csv", B)
    compare(P / "trilha-b/trilha-b.csv", out / "trilha-b.csv")
    run("widths.txt", "trilha-b/larguras-criterion", B)
    run("independent.txt", "auditoria-item5/bench")
    run("bound.txt", "auditoria-item5/ordens")
    run("aws.md", "frente-aws/analisar-aws", "--csv", out / "aws-intercalada.csv")
    compare(P / "frente-aws/aws-intercalada.csv", out / "aws-intercalada.csv")
    require("FALHA" not in (out / "aws.md").read_text(encoding="utf8"), "EC2 technical checks")
    run("starlink.md", "resumir-starlink", P / "item3/starlink.csv", "--modelo", inter)
    scenarios(out)
    if args.traces:
        run("traces.txt", "auditoria-item5/traces", args.traces.resolve(), "--counts", out / "trace-counts.csv")
        compare(P / "auditoria-item5/trace-counts.csv", out / "trace-counts.csv")
    data = out / "figura1-dados.tex"
    run("figure.txt", "item5/dados-figura1", FIGURE_DATA=str(data), BATTERY_CSV=str(out / "trilha-b.csv"))
    require(digest(data) == digest(P / "item5/figura1-dados.tex"), "Figure 1 data")
    for source in ("figure.tex", "figura1.tex"):
        shutil.copyfile(P / "item5" / source, out / source)
    print("PASS. CSV references and Figure 1 data reproduced. Reports:", out)


if __name__ == "__main__":
    main()
