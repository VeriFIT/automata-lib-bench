#!/usr/bin/env python3
"""Runs ARTMC on a word model-checking problem written for matasc-programs/armc.matasc.

The problem is a .mata file of three sections: the NFA of the initial configurations, the length-preserving
two-level NFT of one step, and the NFA of the bad configurations (nfa-bench's
benchmarks/nft/rmc/*/model_checking/*.mata). ARTMC checks trees, so a word a1 ... an becomes the unary tree
an(...a1(start)) over a fresh leaf 'start'; the problem is written in the input format of ARTMC's driver
artmc-run (VeriFIT/artmc) and run with the parameters of armc.matasc mapped to its options:

  abstraction            predicates only: ARTMC's strpres loops abstract by predicates
  verification-direction forward, backward
  predicate-granularity  states (every state of a predicate automaton is a predicate), languages (only its language)
  predicate-seed         bad: ARTMC starts from the bad configurations

Usage, as the binary of the tool 'artmc' (scripts/tools/artmc.sh):
  mata2artmc.py --artmc-run <artmc-run> <program.matasc> [--param=NAME=VALUE ...] <problem.mata>
  mata2artmc.py --convert <problem.mata>        # print the ARTMC problem
"""

import argparse
import subprocess
import sys
from pathlib import Path

LEAF = "start"
# Mata reserves the last two uint32 symbol values for DONT_CARE and EPSILON.
FIRST_SPECIAL_SYMBOL = 0xFFFFFFFE


class Unsupported(Exception):
    """A problem or parameter ARTMC cannot run."""


def parse_sections(text):
    """The sections of a .mata file: (type, keys {name: [values]}, transitions [[tokens]])."""
    sections = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("@"):
            sections.append((line[1:], {}, []))
        elif not sections:
            raise ValueError(f"text before the first section: {line!r}")
        elif line.startswith("%"):
            key, *values = line.split()
            keys = sections[-1][1]
            if key[1:] in keys:
                raise ValueError(f"duplicate header {key}")
            keys[key[1:]] = values
        else:
            sections[-1][2].append(line.split())
    return sections


def symbol_name(symbol):
    """Map numeric .mata symbols to names, leaving 'start' free for the leaf."""
    if symbol in ("<eps>", str(FIRST_SPECIAL_SYMBOL + 1)):
        raise Unsupported("epsilon: ARTMC needs synchronous letter pairs")
    if symbol.isascii() and symbol.isdecimal() and int(symbol) < FIRST_SPECIAL_SYMBOL:
        return f"x{symbol}"
    raise Unsupported(f"non-explicit letter {symbol!r}")


class States:
    """Give independently scoped states names accepted by Timbuk."""

    def __init__(self, prefix):
        self.prefix, self.names = prefix, {}

    def __call__(self, name):
        return self.names.setdefault(name, f"{self.prefix}{len(self.names)}")


def nfa_to_timbuk(section, prefix, letters):
    kind, keys, transitions = section
    if kind != "NFA-explicit":
        raise ValueError(f"expected @NFA-explicit, got @{kind}")
    if keys.get("Alphabet-auto", []) or any(key.startswith("Alphabet-") and key != "Alphabet-auto" for key in keys):
        raise Unsupported("an NFA with other than an automatic explicit alphabet")
    state = States(prefix)
    rules = [f"{LEAF} -> {state(q)}" for q in keys.get("Initial", [])]
    for transition in transitions:
        if len(transition) != 3:
            raise ValueError(f"not an NFA transition: {' '.join(transition)}")
        source, symbol, target = transition
        letter = symbol_name(symbol)
        letters.add(letter)
        rules.append(f"{letter}({state(source)}) -> {state(target)}")
    finals = [state(q) for q in keys.get("Final", [])]
    return "\n".join(
        [f"States {' '.join(state.names.values())}", f"Final States {' '.join(finals)}", "Transitions", *rules]
    )


def nft_to_transducer(section, letters):
    """The pairs of letters of a two-level NFT, as ARTMC's structure-preserving transducer rules."""
    kind, keys, transitions = section
    if kind != "NFT-explicit":
        raise ValueError(f"expected @NFT-explicit, got @{kind}")
    if keys.get("LevelsNum") != ["2"]:
        raise Unsupported("an NFT without two explicit levels")
    if keys.get("Alphabet-auto", []) or any(key.startswith("Alphabet-") and key != "Alphabet-auto" for key in keys):
        raise Unsupported("an NFT with other than an automatic explicit alphabet")
    level = {}
    for item in keys.get("Levels", []):
        name, value = item.rsplit(":", 1)
        if name in level or value not in ("0", "1"):
            raise ValueError(f"invalid or duplicate level: {item}")
        level[name] = value
    boundary = keys.get("Initial", []) + keys.get("Final", [])
    if any(level.get(q) != "0" for q in boundary):
        raise Unsupported("an NFT whose initial and final states aren't all declared at level zero")
    outgoing = {}
    for transition in transitions:
        if len(transition) != 3:
            raise ValueError(f"not an NFT transition: {' '.join(transition)}")
        source, symbol, target = transition
        if source not in level or target not in level or level[source] == level[target]:
            raise Unsupported("an NFT with undeclared levels or a transition that doesn't alternate levels")
        outgoing.setdefault(source, []).append((symbol_name(symbol), target))
    state = States("t")
    initials = [state(q) for q in keys.get("Initial", [])]
    rules = [f"{LEAF} -> {LEAF} : {q}" for q in initials]
    for source, edges in outgoing.items():
        if level[source] == "0":
            for a, middle in edges:
                for b, target in outgoing.get(middle, ()):
                    letters.update((a, b))
                    rules.append(f"{a}({state(source)}) -> {b} : {state(target)}")
    finals = [state(q) for q in keys.get("Final", [])]
    states = list(state.names.values())
    return "\n".join([f"states {' '.join(states)}", f"final {' '.join(finals)}", *rules])


def convert(text):
    """The ARTMC problem of a .mata word model-checking problem."""
    sections = parse_sections(text)
    if [kind for kind, _, _ in sections] != ["NFA-explicit", "NFT-explicit", "NFA-explicit"]:
        raise ValueError("expected the sections @NFA-explicit (Init), @NFT-explicit (step), @NFA-explicit (Bad)")
    letters = set()
    init = nfa_to_timbuk(sections[0], "i", letters)
    transducer = nft_to_transducer(sections[1], letters)
    bad = nfa_to_timbuk(sections[2], "b", letters)
    sigma = " ".join([f"{LEAF}:0", *(f"{letter}:1" for letter in sorted(letters))])
    return "\n".join([f"sigma {sigma}", "init", init, "end", "transducer", transducer, "end", "bad", bad, "end", ""])


def artmc_options(params):
    """artmc-run's options for the parameters of matasc-programs/armc.matasc."""
    options = {}
    for name, value in params.items():
        if name == "abstraction" and value == "predicates":
            pass
        elif name == "verification-direction" and value in ("forward", "backward"):
            options["--direction"] = value
        elif name == "predicate-granularity" and value in ("states", "languages"):
            options["--predicates"] = "all-states" if value == "states" else "initial-states"
        elif name == "predicate-seed" and value == "bad":
            pass
        else:
            raise Unsupported(f"the parameter {name}={value}")
    if params.get("abstraction") != "predicates":
        raise Unsupported("abstraction other than predicates (pass --param=abstraction=predicates)")
    if params.get("predicate-seed") != "bad":
        raise Unsupported("predicate-seed other than bad (pass --param=predicate-seed=bad)")
    return [item for option in options.items() for item in option]


def run(artmc_run, argv):
    if not argv:
        raise ValueError("expected armc.matasc and one input problem")
    program, *rest = argv
    if Path(program).name != "armc.matasc":
        raise Unsupported(f"the program {program}: ARTMC runs matasc-programs/armc.matasc only")
    params, inputs = {}, []
    for arg in rest:
        if arg.startswith("--param="):
            name, sep, value = arg[len("--param=") :].partition("=")
            if not sep:
                raise ValueError(f"expected --param=NAME=VALUE, got {arg}")
            params[name] = value
        else:
            inputs.append(arg)
    if len(inputs) != 1:
        raise ValueError(f"expected one input problem, got {len(inputs)}")
    options = artmc_options(params)
    problem = convert(Path(inputs[0]).read_text())
    return subprocess.run([artmc_run, *options, "/dev/stdin"], input=problem, text=True, check=False).returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--artmc-run", metavar="BINARY", help="run this artmc-run on a program and its input")
    group.add_argument("--convert", metavar="PROBLEM", help="print the ARTMC problem of a .mata problem")
    args, rest = parser.parse_known_args()
    try:
        if args.convert:
            if rest:
                parser.error(f"unexpected arguments: {' '.join(rest)}")
            sys.stdout.write(convert(Path(args.convert).read_text()))
            return 0
        return run(args.artmc_run, rest)
    except Unsupported as error:
        print(f"error: ARTMC cannot run {error}", file=sys.stderr)
        return 3
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
