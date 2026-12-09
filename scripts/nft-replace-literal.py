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

import pynini


CASES = (
    ("overlap", "aba", "x", (None, "ababa", "abaaba", "ab", "")),
    ("deletion", "aa", "", (None, "aaaaa", "baab", "bb", "")),
    ("empty-pattern", "", "x", (None, "aba", "")),
    *(
        (f"pattern-{size}", "a" * size + "b", "xy", (None, "aba"))
        for size in (4, 16, 64)
    ),
)
ALPHABET = "abxy"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mata", help="path to the nft-replace-literal executable")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout)
    writer.writerow(("case", "library", "status", "construction_ns"))
    for name, pattern, replacement, inputs in CASES:
        pairs = []
        for text in inputs:
            if text is None:
                text = pattern + pattern
            pairs.append(
                (text, text.replace(pattern, replacement) if pattern else text)
            )
        elapsed = subprocess.check_output(
            [
                args.mata,
                ALPHABET,
                pattern,
                replacement,
                *(value for pair in pairs for value in pair),
            ],
            text=True,
        )
        writer.writerow((name, "mata", "ok", int(elapsed)))

        start = time.perf_counter_ns()
        sigma_star = pynini.union(*ALPHABET).closure().optimize()
        rule = pynini.cdrewrite(pynini.cross(pattern, replacement), "", "", sigma_star)
        elapsed = time.perf_counter_ns() - start
        for text, expected in pairs:
            image = pynini.compose(text, rule).project("output").optimize()
            if not pynini.equivalent(image, pynini.accep(expected)):
                if pattern:
                    raise ValueError(
                        f"Pynini disagrees with SMT-LIB for {name}: {text!r}"
                    )
                writer.writerow((name, "pynini", "unsupported", ""))
                break
        else:
            writer.writerow((name, "pynini", "ok", elapsed))


if __name__ == "__main__":
    main()
