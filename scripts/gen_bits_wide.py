#!/usr/bin/env python3
"""Generates the bits-wide family: random NFAs over k Boolean variables whose
guards are short cubes, so that the number of minterms grows with k.

usage: scripts/gen_bits_wide.py

For every width k and seed it writes, under inputs/bits-wide/,
  k<k>-s<seed>-a.mata, k<k>-s<seed>-b.mata  two independent random NFAs,
  k<k>-s<seed>-ab.mata                      their disjoint union,
and the instance lists
  inputs/bench-double-bits-wide-inter.input  a;b   (intersection emptiness)
  inputs/bench-double-bits-wide-incl.input   a;ab  (inclusion, always true)
  inputs/bench-single-bits-wide.input        a     (single-automaton programs).
A cube fixes LITERALS of the k variables, so it covers 2^(k - LITERALS)
minterms: explicit alphabets grow exponentially in k, BDDs do not. Every
variable occurs in every automaton, so an NFT encoding has k levels. The output
is a pure function of the constants below; rerunning rewrites the same files.
"""

import random
from pathlib import Path

WIDTHS = [8, 10, 12, 14, 16, 20, 24, 32]
SEEDS = range(10)
STATES = 20
OUT_DEGREE = 3
LITERALS = 3
FINAL_RATIO = 0.25

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "inputs" / "bits-wide"


def random_nfa(rng, width):
    """Returns (initial, finals, transitions) with transitions (src, cube, tgt), a cube a list of (var, positive)."""
    # Draw literal variables from shuffled rounds of all variables, so every one occurs.
    pool = []

    def next_var(taken):
        while True:
            if not pool:
                pool.extend(rng.sample(range(1, width + 1), width))
            var = pool.pop()
            if var not in taken:
                return var
            pool.insert(0, var)

    transitions = []
    for src in range(STATES):
        for _ in range(OUT_DEGREE):
            cube = []
            taken = set()
            for _ in range(LITERALS):
                var = next_var(taken)
                taken.add(var)
                cube.append((var, rng.random() < 0.5))
            transitions.append((src, sorted(cube), rng.randrange(STATES)))
    finals = sorted(rng.sample(range(STATES), max(1, round(STATES * FINAL_RATIO))))
    return [0], finals, transitions


def render(initial, finals, transitions):
    lines = [
        "@NFA-bits",
        "%Initial " + " ".join(f"q{s}" for s in initial),
        "%Final " + " ".join(f"q{s}" for s in finals),
    ]
    for src, cube, tgt in transitions:
        guard = " & ".join(("" if positive else "!") + f"a{var}" for var, positive in cube)
        lines.append(f"q{src} ({guard}) q{tgt}")
    return "\n".join(lines) + "\n"


def shifted(nfa, offset):
    initial, finals, transitions = nfa
    return (
        [s + offset for s in initial],
        [s + offset for s in finals],
        [(src + offset, cube, tgt + offset) for src, cube, tgt in transitions],
    )


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    inter, incl, single = [], [], []
    for width in WIDTHS:
        for seed in SEEDS:
            rng = random.Random(f"bits-wide-{width}-{seed}")
            a = random_nfa(rng, width)
            b = shifted(random_nfa(rng, width), STATES)
            union = tuple(x + y for x, y in zip(a, b, strict=True))
            stem = f"k{width}-s{seed}"
            paths = {}
            for suffix, nfa in (("a", a), ("b", b), ("ab", union)):
                path = OUT / f"{stem}-{suffix}.mata"
                path.write_text(render(*nfa))
                paths[suffix] = f"./{path.relative_to(ROOT)}"
            inter.append(f"{paths['a']};{paths['b']}")
            incl.append(f"{paths['a']};{paths['ab']}")
            single.append(paths["a"])
    (ROOT / "inputs" / "bench-double-bits-wide-inter.input").write_text("\n".join(inter) + "\n")
    (ROOT / "inputs" / "bench-double-bits-wide-incl.input").write_text("\n".join(incl) + "\n")
    (ROOT / "inputs" / "bench-single-bits-wide.input").write_text("\n".join(single) + "\n")


if __name__ == "__main__":
    main()
