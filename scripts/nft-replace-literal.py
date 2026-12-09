# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = ["pynini==2.1.7"]
# ///
"""Check literal SMT-LIB replace_all and time construction only."""

import argparse
import csv
from collections import Counter
from pathlib import Path
import re
import random
import subprocess
import sys
import time


SYNTHETIC_CASES = (
    ("overlap", "aba", "x", (None, "ababa", "abaaba", "ab", "")),
    ("deletion", "aa", "", (None, "aaaaa", "baab", "bb", "")),
    ("empty-pattern", "", "x", (None, "aba", "")),
    *((f"pattern-{size}", "a" * size + "b", "xy", (None, "aba")) for size in (4, 16, 64)),
)
WEBAPP_CASES = (
    # SMT-LIB QF_SLIA/20230403-webapp/lan-rep-all/lan_replace_all107.smt2
    ("webapp-escape-lt", "<", "&lt;", (None, "<a>", "aba", "")),
    ("webapp-escape-gt", ">", "&gt;", (None, "<a>", "aba", "")),
    # SMT-LIB QF_SLIA/20230403-webapp/lan-rep-all/lan_replace_all101.smt2
    ("webapp-unescape-apostrophe", "\\\\'", "\\'", (None, "'a", "aba", "")),
    ("webapp-unescape-backslash", "\\\\\\\\", "\\\\", (None, "\\", "aba", "")),
)
ALPHABET = "abxy"


def crossover_cases():
    rng = random.Random(0)
    mixed = "b" + "".join(rng.choices("ax", k=95))
    for length in (32, 48, 56, 64, 72, 80, 96):
        yield (
            f"sweep-repeated-{length}",
            "a" * (length - 1) + "b",
            "xy",
            (None, "aba"),
        )
        yield (f"sweep-mixed-{length}", mixed[:length], "xy", (None, "aba"))


FAMILIES = ("20230331-transducer-plus", "20230403-webapp")
TOKEN = re.compile(r';[^\n]*|"(?:[^"]|"")*"|\|[^|]*\||[()]|[^\s();"|]+')


def corpus_rules(root):
    seen = set()
    counts = Counter()
    for family in FAMILIES:
        files = sorted((root / family).rglob("*.smt2"))
        if not files:
            raise ValueError(f"no SMT-LIB files under {root / family}")
        for path in files:
            text = path.read_text(encoding="utf-8")
            stack = []
            for match in TOKEN.finditer(text):
                token = match[0]
                if token.startswith(";"):
                    continue
                if token == "(":
                    stack.append((match.start(), []))
                elif token == ")":
                    offset, terms = stack.pop()
                    if stack:
                        stack[-1][1].append(None)
                    if not terms:
                        continue
                    if terms[0] == "str.replace_re_all":
                        counts["regex"] += 1
                    if terms[0] != "str.replace_all":
                        continue
                    if len(terms) != 4 or any(t is None or not t.startswith('"') for t in terms[2:]):
                        counts["nonliteral"] += 1
                        continue
                    rule = tuple(t[1:-1].replace('""', '"') for t in terms[2:])
                    if any(re.search(r"[^ -~]|\\u(?:[0-9a-fA-F]{4}|\{[0-9a-fA-F]+\})", t) for t in rule):
                        counts["outside_plain_ascii"] += 1
                    elif rule in seen:
                        counts["duplicate"] += 1
                    else:
                        seen.add(rule)
                        counts["unique"] += 1
                        line = text.count("\n", 0, offset) + 1
                        yield (
                            f"{path.relative_to(root)}:{line}:{offset}",
                            *rule,
                            (None, "aba", ""),
                        )
                elif stack:
                    stack[-1][1].append(token)
    print(
        "Corpus terms: "
        + ", ".join(
            f"{key}={counts[key]}"
            for key in (
                "unique",
                "duplicate",
                "nonliteral",
                "outside_plain_ascii",
                "regex",
            )
        ),
        file=sys.stderr,
    )


def measure_pynini(alphabet, pattern, replacement, pairs):
    import pynini

    start = time.perf_counter_ns()
    sigma_star = pynini.union(*(pynini.escape(symbol) for symbol in alphabet)).closure().optimize()
    rule = pynini.cdrewrite(
        pynini.cross(pynini.escape(pattern), pynini.escape(replacement)),
        "",
        "",
        sigma_star,
    )
    elapsed = time.perf_counter_ns() - start
    application = 0
    for text, expected in pairs:
        acceptor = pynini.accep(pynini.escape(text))
        start = time.perf_counter_ns()
        image = pynini.compose(acceptor, rule).project("output")
        application += time.perf_counter_ns() - start
        if not pynini.equivalent(image.optimize(), pynini.accep(pynini.escape(expected))):
            if not pattern:
                return None
            raise ValueError(f"Pynini disagrees with SMT-LIB for {pattern!r} on {text!r}")
    return (
        elapsed,
        application,
        rule.num_states(),
        sum(rule.num_arcs(s) for s in rule.states()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mata", help="path to the nft-replace-literal executable")
    parser.add_argument("--repeat", type=int, default=5, help="samples per rule and library")
    parser.add_argument(
        "--corpus",
        type=Path,
        help="SMT-LIB QF_SLIA directory containing both source families",
    )
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    writer = csv.writer(sys.stdout)
    writer.writerow(
        (
            "case",
            "library",
            "sample",
            "status",
            "construction_ns",
            "application_ns",
            "native_states",
            "native_transitions",
            "pattern_length",
            "replacement_length",
            "alphabet_size",
        )
    )
    corpus = WEBAPP_CASES if args.corpus is None else tuple(corpus_rules(args.corpus))
    cases = (*SYNTHETIC_CASES, *crossover_cases(), *corpus)
    for name, pattern, replacement, inputs in cases:
        pairs = []
        for text in inputs:
            if text is None:
                text = pattern + pattern
            pairs.append((text, text.replace(pattern, replacement) if pattern else text))
        alphabet = "".join(sorted(set(ALPHABET + pattern + replacement).union(*(text for text, _ in pairs))))
        operands = [
            alphabet,
            pattern,
            replacement,
            *(value for pair in pairs for value in pair),
        ]
        mata = [args.mata, *operands]
        features = (len(pattern), len(replacement), len(alphabet))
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
                        writer.writerow(
                            (
                                name,
                                library,
                                "",
                                "unsupported",
                                "",
                                "",
                                "",
                                "",
                                *features,
                            )
                        )
                        continue
                else:
                    continue
                writer.writerow((name, library, sample, "ok", *elapsed.split(), *features))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pynini-worker"]:
        alphabet, pattern, replacement, *words = sys.argv[2:]
        elapsed = measure_pynini(alphabet, pattern, replacement, zip(words[::2], words[1::2]))
        print("unsupported" if elapsed is None else " ".join(map(str, elapsed)))
    else:
        main()
