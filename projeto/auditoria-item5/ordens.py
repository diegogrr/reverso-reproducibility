"""Check the counterexample and the combinatorial ceiling, not a timing run."""
from itertools import permutations
from pathlib import Path
import runpy

rule = runpy.run_path(str(Path(__file__).resolve().parents[1] / "projetar-starlink.py"))["apply_rule"]


def check(order):
    # The sequence is a permutation of 1..N. Compare a delayed datagram with
    # the largest sequence number received so far, as in the pilot.
    largest = lag = 0
    for s in order:
        lag = max(lag, largest - s)
        largest = max(largest, s)
    above, saved, _ = rule((s-1)*1298 for s in order)
    return lag, saved, above


def bound(n, limit):
    return n - (n + limit)//(limit+1)


def paired(n):
    assert n % 2 == 0
    return [x for j in range(n, 2, -2) for x in (j-1, j)] + [2, 1]


def main():
    for n in range(2, 9):
        best = [0]*n
        for order in permutations(range(1, n+1)):
            lag, saved, _ = check(order)
            best[lag] = max(best[lag], saved)
        assert all(max(best[:d+1]) == bound(n, d) for d in range(n))
    for n in (4, 156):
        print(n, "pairs, lag/saved/above", check(paired(n)))
        assert check(paired(n)) == (n-1, n-1, n-1)
    for block in (list(range(26, 0, -1)), paired(26)):
        order = [k+x for k in range(0, 156, 26) for x in block]
        print("26:", block[:4], check(order))
        assert check(order) == (25, bound(156, 30), 150)


if __name__ == "__main__":
    main()
