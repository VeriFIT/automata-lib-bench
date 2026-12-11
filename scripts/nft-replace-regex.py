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
from collections import Counter
from pathlib import Path


ALPHABET = "abx"
CORPUS_ALPHABET = "".join(map(chr, range(32, 127)))
FAMILIES = ("20230331-transducer-plus", "20230403-webapp")
TOKEN = re.compile(r';[^\n]*|"(?:[^"]|"")*"|\|[^|]*\||[()]|[^\s();"|]+')
UNICODE_ESCAPE = re.compile(r"\\u(?:([0-9a-fA-F]{4})|\{([0-9a-fA-F]{1,5})\})")
REGEX_OPS = {"re.++": "concat", "re.union": "union", "re.*": "star", "re.+": "plus"}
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


def literal(term):
    if not isinstance(term, str) or not term.startswith('"'):
        raise ValueError("nonliteral string operand")
    text = UNICODE_ESCAPE.sub(lambda match: chr(int(match[1] or match[2], 16)), term[1:-1].replace('""', '"'))
    if any(ch not in CORPUS_ALPHABET for ch in text):
        raise ValueError("outside printable ASCII")
    return text


def regex_tree(term):
    if term == "re.allchar":
        return ("allchar",)
    if isinstance(term, tuple) and term:
        op, *args = term
        if op == "str.to_re" and len(args) == 1:
            return literal(args[0])
        if (op in ("re.*", "re.+") and len(args) == 1) or (op in ("re.++", "re.union") and len(args) >= 2):
            return (REGEX_OPS[op], *(regex_tree(arg) for arg in args))
    else:
        op = term
    raise ValueError(f"unsupported regex operator: {op}")


def corpus_rules(root):
    raw = {}
    totals, unsupported = Counter(), Counter()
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
                    term = tuple(terms)
                    if stack:
                        stack[-1][1].append(term)
                    if len(term) == 4 and term[0] == "str.replace_re_all":
                        totals[family] += 1
                        key = term[2:]
                        if key not in raw:
                            line = text.count("\n", 0, offset) + 1
                            raw[key] = (f"{path.relative_to(root)}:{line}:{offset}", 0)
                        source, count = raw[key]
                        raw[key] = (source, count + 1)
                elif stack:
                    stack[-1][1].append(token)
    unique = {}
    for (pattern, replacement), (source, count) in raw.items():
        try:
            key = (regex_tree(pattern), literal(replacement))
        except ValueError as error:
            unsupported[str(error)] += count
            print(f"{source}: skipped {count} occurrence(s): {error}", file=sys.stderr)
            continue
        first, prior = unique.get(key, (source, 0))
        unique[key] = (first, prior + count)
    for family in FAMILIES:
        print(f"{family}: {totals[family]} regex replacement occurrences", file=sys.stderr)
    print(
        f"Corpus: {len(unique)} unique supported rules, "
        f"{sum(count for _, count in unique.values()) - len(unique)} supported duplicates, "
        f"{sum(unsupported.values())} unsupported occurrences",
        file=sys.stderr,
    )
    for (tree, replacement), (source, count) in unique.items():
        yield source, tree, replacement, count


def pattern_examples(tree):
    """Return a short and an extended matching word, without enumerating the language."""
    if isinstance(tree, str):
        return tree, tree
    op, *args = tree
    if op == "allchar":
        return "a", "x"
    parts = [pattern_examples(arg) for arg in args]
    if op == "union":
        return min((short for short, _ in parts), key=len), max((long for _, long in reversed(parts)), key=len)
    if op == "concat":
        return tuple("".join(part) for part in zip(*parts, strict=True))
    short, long = parts[0]
    return ("" if op == "star" else short), long * 2


def regex_source(tree, alphabet):
    if isinstance(tree, str):
        return re.escape(tree)
    op, *args = tree
    if op == "allchar":
        return "[" + re.escape(alphabet) + "]"
    parts = [regex_source(arg, alphabet) for arg in args]
    if op == "union":
        return "(?:" + "|".join(parts) + ")"
    if op == "concat":
        return "".join(parts)
    return "(?:" + parts[0] + ")" + ("*" if op == "star" else "+")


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


def long_workloads(pattern, replacement, short, long, alphabet, length):
    """Periodic words of at least `length` characters: repeated matches, a near miss, no match.

    Each class is built from a short unit checked with the oracle on four repetitions; the expected
    output of the long word is the unit's output repeated, which both libraries then check at full length.
    A class the rule cannot have (a near miss of a one-character match, no match of `.*`) is omitted.
    """
    match = short or long
    units = {"match": match if match else None}
    units["near-miss"] = next(
        (
            match[:cut] + char
            for cut in range(len(match) - 1, 0, -1)
            for char in alphabet
            if replace_oracle(pattern, (match[:cut] + char) * 4, replacement) == (match[:cut] + char) * 4
        ),
        None,
    )
    units["no-match"] = next(
        (char for char in alphabet if replace_oracle(pattern, char * 4, replacement) == char * 4), None
    )
    workloads = {}
    for kind, unit in units.items():
        if unit is None:
            continue
        image = replace_oracle(pattern, unit, replacement)
        if any(replace_oracle(pattern, unit * k, replacement) != image * k for k in (2, 3, 4)):
            print(f"{kind} unit {unit!r} is not periodic under replacement; omitted", file=sys.stderr)
            continue
        count = -(-length // len(unit))
        workloads[kind] = (unit * count, image * count)
    return workloads


def pynini_worker(mode, tree, alphabet, replacement, options, words):
    import pynini

    def alphabet_acceptor():
        return pynini.union(*(pynini.escape(ch) for ch in alphabet)).optimize()

    def acceptor(node):
        if isinstance(node, str):
            return pynini.accep(pynini.escape(node))
        op, *args = node
        if op == "allchar":
            return alphabet_acceptor()
        if op == "union":
            return pynini.union(*(acceptor(arg) for arg in args))
        if op == "concat":
            return pynini.concat(*(acceptor(arg) for arg in args))
        return acceptor(args[0]).closure(0 if op == "star" else 1)

    application_repeats = 1
    if options[:1] and options[0].startswith("--application-repeat="):
        application_repeats = int(options[0].split("=", 1)[1])
    repeats = application_repeats
    if repeats < 1:
        raise ValueError("application repeat must be positive")
    pattern = acceptor(tree).optimize()
    start = time.perf_counter_ns()
    sigma = alphabet_acceptor()
    sigma_star = sigma.copy().closure().optimize()
    adaptation_start = time.perf_counter_ns()
    if mode == "adapted":
        # Delete accepted words that extend a nonempty accepted prefix.
        nonempty = pynini.difference(pattern, pynini.accep("")).optimize()
        longer = (nonempty + sigma.closure(1)).optimize()
        pattern = pynini.difference(nonempty, longer).optimize()
    rewrite_start = time.perf_counter_ns()
    result = pynini.cdrewrite(pynini.cross(pattern, pynini.escape(replacement)), "", "", sigma_star)
    built = time.perf_counter_ns()
    application = [0]
    for text, expected in itertools.batched(words, 2, strict=True):
        for repeat in range(repeats):
            apply_start = time.perf_counter_ns()
            image = pynini.compose(pynini.accep(pynini.escape(text)), result).project("output")
            application[-1] += time.perf_counter_ns() - apply_start
        # Image is exactly {expected}: nothing else, and expected is in it. Unlike optimize() + equivalent(),
        # this stays linear in the word, which matters for --lengths.
        singleton = pynini.accep(pynini.escape(expected))
        if (
            pynini.difference(image, singleton).connect().num_states() != 0
            or pynini.compose(image, singleton).connect().num_states() == 0
        ):
            if mode != "native":
                raise ValueError(f"Pynini {mode}: {text!r} did not map to exactly {expected!r}")
            return {"input": text, "expected": expected}
        application.append(0)
    application.pop()
    return built - start, application, rewrite_start - adaptation_start, built - rewrite_start


def call(command, operands):
    """Run a worker; INPUT/EXPECTED operands go through stdin, as long words exceed the argument size limit."""
    stdin = "".join(f"{operand}\n" for operand in operands)
    return json.loads(subprocess.check_output(command, input=stdin, text=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mata", help="path to the nft-replace-regex executable")
    parser.add_argument("--repeat", type=int, default=5, help="timed constructions per rule and library")
    parser.add_argument(
        "--application-repeat", type=int, default=5, help="image applications per probe and construction"
    )
    parser.add_argument("--corpus", type=Path, help="SMT-LIB QF_SLIA directory containing both source families")
    parser.add_argument(
        "--lengths",
        type=lambda text: [int(n) for n in text.split(",")],
        help="time long periodic workloads of these comma-separated lengths instead of the short probes",
    )
    args = parser.parse_args()
    if args.repeat < 1 or args.application_repeat < 1 or any(n < 1 for n in args.lengths or ()):
        parser.error("--repeat, --application-repeat and --lengths must be positive")
    inputs = tuple("".join(chars) for n in range(6) for chars in itertools.product(ALPHABET, repeat=n))
    commands = []
    cases = (
        [(name, tree, replacement, 0, example, expected) for name, tree, replacement, example, expected in CASES]
        if args.corpus is None
        else [
            (source, tree, replacement, count, None, None)
            for source, tree, replacement, count in corpus_rules(args.corpus)
        ]
    )
    if not cases:
        parser.error("no supported regex replacement rules")
    alphabet = ALPHABET if args.corpus is None else CORPUS_ALPHABET
    for name, tree, replacement, occurrences, example, expected in cases:
        source = regex_source(tree, alphabet)
        membership = re.compile(source)
        if example is not None and replace_oracle(membership, example, replacement) != expected:
            raise AssertionError(f"oracle disagrees with the specified example for {name}")
        short, long = pattern_examples(tree)
        timed_probes = tuple(
            dict.fromkeys(("", example if example is not None else short, long, short + long, "x" + long + "b"))
        )
        probes = sorted({*inputs, *alphabet, *timed_probes, short[:-1], long[:-1]}, key=lambda text: (len(text), text))
        operands = [value for text in probes for value in (text, replace_oracle(membership, text, replacement))]
        mata = [args.mata, alphabet, source, replacement]
        pynini = [sys.executable, __file__, "--pynini-worker"]
        rule = [json.dumps(tree), alphabet, replacement]
        adapted = [*pynini, "adapted", *rule]
        native = call([*pynini, "native", *rule], operands)
        if isinstance(native, dict):
            print(
                f"{name}: native Pynini disagrees on {native['input']!r}; expected {native['expected']!r}",
                file=sys.stderr,
            )
        else:
            print(f"{name}: native Pynini passed these probes", file=sys.stderr)
        call(mata, operands)
        call(adapted, operands)
        print(f"{name}: Mata and adapted Pynini checked on {len(probes)} inputs", file=sys.stderr)
        timed = (
            [("", [(text, text, replace_oracle(membership, text, replacement)) for text in timed_probes])]
            if args.lengths is None
            else [
                (
                    length,
                    [
                        (kind, *pair)
                        for kind, pair in long_workloads(membership, replacement, short, long, alphabet, length).items()
                    ],
                )
                for length in args.lengths
            ]
        )
        repeat_option = f"--application-repeat={args.application_repeat}"
        for length, workloads in timed:
            if not workloads:
                print(f"{name}: no long workload of length {length}", file=sys.stderr)
                continue
            timed_operands = [value for _, text, expected in workloads for value in (text, expected)]
            labels = [label if length != "" else json.dumps(label) for label, _, _ in workloads]
            lengths = [len(text) for _, text, _ in workloads]
            metadata = (
                name,
                source,
                replacement,
                occurrences,
                len(alphabet),
                len(workloads),
                membership.fullmatch("") is not None,
            )
            commands.append(
                (
                    metadata,
                    list(zip(labels, lengths, strict=True)),
                    [args.mata, repeat_option, *mata[1:]],
                    [*adapted, repeat_option],
                    timed_operands,
                )
            )

    writer = csv.writer(sys.stdout)
    writer.writerow(
        (
            "case",
            "regex",
            "replacement",
            "corpus_occurrences",
            "alphabet_size",
            "application_probes",
            "nullable",
            "probe",
            "probe_length",
            "library",
            "sample",
            "application_repeats",
            "construction_ns",
            "application_ns",
            "adaptation_ns",
            "rewrite_ns",
        )
    )
    for metadata, probes, mata, adapted, operands in commands:
        pair = (("mata", mata), ("pynini-adapted", adapted))
        for sample in range(1, args.repeat + 1):
            for library, command in pair if sample % 2 else reversed(pair):
                construction, applications, adaptation, rewrite = call(command, operands)
                for (probe, probe_length), application in zip(probes, applications, strict=True):
                    writer.writerow(
                        (
                            *metadata,
                            probe,
                            probe_length,
                            library,
                            sample,
                            args.application_repeat,
                            construction,
                            application,
                            adaptation,
                            rewrite,
                        )
                    )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pynini-worker"]:
        mode, tree, alphabet, replacement, *options = sys.argv[2:]
        words = sys.stdin.read().split("\n")[:-1]
        print(json.dumps(pynini_worker(mode, json.loads(tree), alphabet, replacement, options, words)))
    else:
        main()
