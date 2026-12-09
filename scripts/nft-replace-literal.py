# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = ["pynini==2.1.7"]
# ///
"""Check literal SMT-LIB replace_all and time construction only."""

import argparse
import csv
import subprocess
import sys
import time


CASES = (
    ("overlap", "aba", "x", (None, "ababa", "abaaba", "ab", "")),
    ("deletion", "aa", "", (None, "aaaaa", "baab", "bb", "")),
    ("empty-pattern", "", "x", (None, "aba", "")),
    *(
        (f"pattern-{size}", "a" * size + "b", "xy", (None, "aba"))
        for size in (4, 16, 64)
    ),
    # SMT-LIB QF_SLIA/20230403-webapp/lan-rep-all/lan_replace_all107.smt2
    ("webapp-escape-lt", "<", "&lt;", (None, "<a>", "aba", "")),
    ("webapp-escape-gt", ">", "&gt;", (None, "<a>", "aba", "")),
    # SMT-LIB QF_SLIA/20230403-webapp/lan-rep-all/lan_replace_all101.smt2
    ("webapp-unescape-apostrophe", "\\\\'", "\\'", (None, "'a", "aba", "")),
    ("webapp-unescape-backslash", "\\\\\\\\", "\\\\", (None, "\\", "aba", "")),
)
ALPHABET = "abxy"


def measure_pynini(alphabet, pattern, replacement, pairs):
    import pynini

    start = time.perf_counter_ns()
    sigma_star = (
        pynini.union(*(pynini.escape(symbol) for symbol in alphabet))
        .closure()
        .optimize()
    )
    rule = pynini.cdrewrite(
        pynini.cross(pynini.escape(pattern), pynini.escape(replacement)),
        "",
        "",
        sigma_star,
    )
    elapsed = time.perf_counter_ns() - start
    for text, expected in pairs:
        image = pynini.compose(pynini.escape(text), rule).project("output").optimize()
        if not pynini.equivalent(image, pynini.accep(pynini.escape(expected))):
            if not pattern:
                return None
            raise ValueError(
                f"Pynini disagrees with SMT-LIB for {pattern!r} on {text!r}"
            )
    return elapsed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mata", help="path to the nft-replace-literal executable")
    parser.add_argument(
        "--repeat", type=int, default=5, help="samples per rule and library"
    )
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    writer = csv.writer(sys.stdout)
    writer.writerow(("case", "library", "sample", "status", "construction_ns"))
    for name, pattern, replacement, inputs in CASES:
        pairs = []
        for text in inputs:
            if text is None:
                text = pattern + pattern
            pairs.append(
                (text, text.replace(pattern, replacement) if pattern else text)
            )
        alphabet = "".join(
            sorted(
                set(ALPHABET + pattern + replacement).union(
                    *(text for text, _ in pairs)
                )
            )
        )
        operands = [
            alphabet,
            pattern,
            replacement,
            *(value for pair in pairs for value in pair),
        ]
        mata = [args.mata, *operands]
        pynini = [sys.executable, __file__, "--pynini-worker", *operands]
        supported = True
        for sample in range(1, args.repeat + 1):
            libraries = ("mata", "pynini") if sample % 2 else ("pynini", "mata")
            for library in libraries:
                if library == "mata":
                    elapsed = subprocess.check_output(mata, text=True).strip()
                elif supported:
                    elapsed = subprocess.check_output(pynini, text=True).strip()
                    if elapsed == "unsupported":
                        supported = False
                        writer.writerow((name, library, "", "unsupported", ""))
                        continue
                else:
                    continue
                writer.writerow((name, library, sample, "ok", elapsed))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pynini-worker"]:
        alphabet, pattern, replacement, *words = sys.argv[2:]
        elapsed = measure_pynini(
            alphabet, pattern, replacement, zip(words[::2], words[1::2])
        )
        print("unsupported" if elapsed is None else elapsed)
    else:
        main()
