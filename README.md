# QUIC VReverso under packet reordering

Research artifact for *Avaliação Experimental do Impacto da Reordenação de Pacotes na Eficiência do QUIC VReverso*, by Francisco Diego Garrido da Silva, Universidade Federal de São Paulo (UNIFESP), 2026.

How much of the receiver's processing gain survives when datagrams arrive out of order? The experiments repeat the benchmarks in [Rochet's Reverso study](https://doi.org/10.1145/3787927.3787929) and vary how often a stream develops gaps and how long they last. The quantity measured is CPU time at the receiver. Starlink results are projections from TCP records.

## Reproduce the analysis offline

Use Python 3.13 with NumPy. The reference environment used Python 3.13.8 and NumPy 2.4.3. From the repository root, install the dependency once in a virtual environment.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
bash reproduce.sh
```

On Windows, use PowerShell and the virtual environment's interpreter directly.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -I -B -X utf8 reproduce.py
```

With NumPy already installed, run `python reproduce.py --verify-only` for a short integrity check. A full run takes several minutes and needs no Docker daemon, cloud account or network connection. It writes to a fresh `audit-output/run-…/` directory and leaves the archived runs intact. Each report is listed in the [results map](docs/results-mapping.md).

The full run checks the recorded environments, recovers Criterion estimates from samples, rebuilds four CSV summaries, recomputes the scenario statistics and compares Figure 1 data with the article's plotting input. A failed comparison exits with an error. A successful run ends with `PASS`. The reports retain the article's Portuguese terminology.

## Where to start

| Goal | Guide |
| --- | --- |
| Trace a table, figure or claim back to its inputs | [Results map](docs/results-mapping.md) |
| Interpret timing, exclusions and uncertainty | [Methods and limits](docs/methodology.md) |
| Reprocess all TCP traces, render Figure 1 or run new benchmarks | [Environment and commands](docs/environment.md) |

For a concrete check, open `battery.md` and compare `hold-4x4` with `hold-4x30`. Both preserve eight frames per batch. On the AMD Ryzen 5 5500U, the performance build's mean time penalty increased from 4.83% to 12.83%. The paired bootstrap in `independent.txt` uses the same in-order reference for both measurements. Each contributing run has its own `ambiente.txt` under `resultados/`.

## Attribution and reuse

- Cite this artifact using [CITATION.cff](CITATION.cff). The [root license](LICENSE) is Apache-2.0 for original code. Upstream notices and data terms are retained separately.
- The modified benchmark derives from [quiceh at afa5481](https://github.com/UNamur-PSLab/quiceh/tree/afa5481451330460b3a4450b957b377d1573d44a), in particular `quiceh/benches/quic_benchmarks.rs`. The [BSD-2-Clause notice](LICENSES/quiceh-COPYING) accompanies the derived source and patches.
- [Hendrik Cech, Nitinder Mohan and Jörg Ott, 2026](https://doi.org/10.14459/2026mp1856124), *Dissecting the StarLink: Characterizing Queuing and Flow Dynamics in the Starlink Network*, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). `starlink.csv` and `trace-counts.csv` contain derived statistics, including imputed arrival orders and a tie permutation. Original packet records remain with [mediaTUM](https://mediatum.ub.tum.de/1856124).
