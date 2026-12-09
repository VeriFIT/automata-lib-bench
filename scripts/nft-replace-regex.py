# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = ["pynini==2.1.7"]
# ///
"""Check SMT-LIB str.replace_re_all and benchmark equivalent constructions."""

import argparse
import csv
import itertools
import json
import re
import subprocess
import sys
import time


ALPHABET = "abx"
# Literal strings and small (operator, operands...) trees are shared by both builders.
CASES = (
    ("shortest", ("union", "a", "aa"), "x", "aa", "xx"),
    ("leftmost", ("union", "ab", "b"), "x", "ab", "x"),
    ("overlap", ("union", "aba", "bab"), "x", "ababa", "xba"),
    ("nullable-star", ("star", "a"), "x", "baa", "bxx"),
    ("nullable-union", ("union", "", "ab", "aba"), "x", "aba", "xa"),
    ("empty-only", "", "x", "aba", "aba"),
    ("deletion", ("union", "ab", "ba"), "", "aba", "a"),
    ("no-match", ("union", "ab", "ba"), "x", "bbb", "bbb"),
    ("no-rescan", ("union", "a", "ab"), "aa", "a", "aa"),
    ("unbounded", ("concat", ("star", "a"), "b"), "x", "aaaab", "x"),
)


def regex_source(tree):
    if isinstance(tree, str):
        return re.escape(tree)
    op, *args = tree
    parts = [regex_source(arg) for arg in args]
    if op == "union":
        return "(?:" + "|".join(parts) + ")"
    if op == "concat":
        return "".join(parts)
    return "(?:" + parts[0] + ")*"


def replace_oracle(pattern, text, replacement):
    """Use full membership tests, independent of regex engine matching priority."""
    result = []
    start = 0
    while start < len(text):
        for end in range(start + 1, len(text) + 1):
            if pattern.fullmatch(text, start, end):
                result.append(replacement)
                start = end
                break
        else:
            result.append(text[start])
            start += 1
    return "".join(result)


def pynini_worker(mode, tree, alphabet, replacement, words):
    import pynini

    def acceptor(node):
        if isinstance(node, str):
            return pynini.accep(pynini.escape(node))
        op, *args = node
        if op == "union":
            return pynini.union(*(acceptor(arg) for arg in args))
        if op == "concat":
            return pynini.concat(*(acceptor(arg) for arg in args))
        return acceptor(args[0]).closure()

    pattern = acceptor(tree).optimize()
    start = time.perf_counter_ns()
    sigma = pynini.union(*(pynini.escape(ch) for ch in alphabet)).optimize()
    sigma_star = sigma.copy().closure().optimize()
    if mode == "adapted":
        # Delete accepted words that extend a nonempty accepted prefix.
        nonempty = pynini.difference(pattern, pynini.accep("")).optimize()
        longer = (nonempty + sigma.closure(1)).optimize()
        pattern = pynini.difference(nonempty, longer).optimize()
    result = pynini.cdrewrite(pynini.cross(pattern, pynini.escape(replacement)), "", "", sigma_star)
    elapsed = time.perf_counter_ns() - start
    for text, expected in itertools.batched(words, 2, strict=True):
        image = pynini.compose(pynini.escape(text), result).project("output").optimize()
        if not pynini.equivalent(image, pynini.accep(pynini.escape(expected))):
            if mode != "native":
                raise ValueError(f"Pynini {mode}: {text!r} did not map to exactly {expected!r}")
            return {"input": text, "expected": expected}
    return elapsed


def call(command):
    return json.loads(subprocess.check_output(command, text=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mata", help="path to the nft-replace-regex executable")
    parser.add_argument("--repeat", type=int, default=5, help="timed constructions per rule and library")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    inputs = tuple("".join(chars) for n in range(6) for chars in itertools.product(ALPHABET, repeat=n))
    commands = []
    for name, tree, replacement, example, expected in CASES:
        source = regex_source(tree)
        membership = re.compile(source)
        if replace_oracle(membership, example, replacement) != expected:
            raise AssertionError(f"oracle disagrees with the specified example for {name}")
        probes = sorted({*inputs, example}, key=lambda text: (len(text), text))
        operands = [value for text in probes for value in (text, replace_oracle(membership, text, replacement))]
        mata = [args.mata, ALPHABET, source, replacement]
        pynini = [sys.executable, __file__, "--pynini-worker"]
        rule = [json.dumps(tree), ALPHABET, replacement]
        adapted = [*pynini, "adapted", *rule]
        native = call([*pynini, "native", *rule, *operands])
        if isinstance(native, dict):
            print(
                f"{name}: native Pynini disagrees on {native['input']!r}; expected {native['expected']!r}",
                file=sys.stderr,
            )
        else:
            print(f"{name}: native Pynini passed these probes", file=sys.stderr)
        call([*mata, *operands])
        call([*adapted, *operands])
        print(f"{name}: Mata and adapted Pynini checked on {len(probes)} inputs", file=sys.stderr)
        commands.append((name, mata, adapted))

    writer = csv.writer(sys.stdout)
    writer.writerow(("case", "library", "sample", "construction_ns"))
    for name, mata, adapted in commands:
        pair = (("mata", mata), ("pynini-adapted", adapted))
        for sample in range(1, args.repeat + 1):
            for library, command in pair if sample % 2 else reversed(pair):
                writer.writerow((name, library, sample, call(command)))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pynini-worker"]:
        mode, tree, alphabet, replacement, *words = sys.argv[2:]
        print(json.dumps(pynini_worker(mode, json.loads(tree), alphabet, replacement, words)))
    else:
        main()
