#!/usr/bin/env python3
"""Check that the transducer (NFT) libraries compute the same results, on a sample of the instances of an NFT suite.

The benchmark run cross-checks only the emptiness of each result ('result'). This script runs, for a few instances of
every family of every experiment, each given interpreter in each of its variants with '--dump', which writes the
automata the program checks for emptiness, and compares them with those of the first interpreter's default variant
by cc-programs/nft-same-relation.cc: equal domains and ranges, and equal images of the first words of the domain
(complete for languages; for transducers, whose equivalence is undecidable, a necessary condition).

The interpreters are the binaries scripts/bench.py builds (bin/<tool>-<slug>), the tool named by the longest tool
name of scripts/tools/ the binary's name starts with; a variant whose 'tools' leave the tool out is skipped. The
checker is built with
    scripts/build_version.sh --program cc-programs/nft-same-relation.cc mata <rev>
into build/versions/mata/<slug>/mata/programs/nft-same-relation.

usage: nft-crosscheck.py --checker BIN [--suite TOML] [--only EXP,...] [--per-family N] [--timeout S]
                         [--memout GB] [--output DIR] BASELINE-BIN OTHER-BIN...
Writes DIR/crosscheck.tsv (one row per instance and method) and prints, per experiment and method, how many results
are the same, differ, or could not be compared; exits with 1 when a result differs.
"""

import argparse
import collections
import pathlib
import re
import resource
import subprocess
import sys
import tempfile
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def experiments(suite):
    """The defaults of the suite and its experiments, each with what it extends merged in."""
    data = tomllib.loads(suite.read_text(encoding="utf-8"))
    raw = data.get("experiment", {})

    def resolve(name):
        spec = dict(raw[name])
        parent = spec.pop("extends", None)
        if parent is None:
            return spec
        merged = resolve(parent)
        merged.update(spec)
        return merged

    return data.get("defaults", {}), {name: resolve(name) for name in raw}


def tool_of(binary, tools):
    matches = [tool for tool in tools if binary.name.startswith(tool + "-")]
    if not matches:
        sys.exit(f"nft-crosscheck: no tool of scripts/tools/ is named by {binary.name}")
    return max(matches, key=len)


def variants(spec, tool):
    """(name, arguments) of every variant of the experiment that the tool runs."""
    result = []
    for name, variant in spec.get("variants", {"default": ""}).items():
        if isinstance(variant, str):
            result.append((name, variant.split()))
        elif tool in variant.get("tools", [tool]):
            result.append((name, variant.get("args", "").split()))
    return result


def sample(inputs, family, per_family):
    """per_family files of every family of the inputs' glob, spread evenly over its sorted files."""
    glob = inputs["glob"] if isinstance(inputs, dict) else inputs
    groups = collections.defaultdict(list)
    for path in sorted(ROOT.glob(glob)):
        match = family.search(str(path.relative_to(ROOT)))
        groups[match.group(1) if match else ""].append(path)
    picked = []
    for name, files in sorted(groups.items()):
        count = min(per_family, len(files))
        picked += [(name, files[i * len(files) // count]) for i in range(count)]
    return picked


def run(command, timeout, memout):
    """'ok', 'timeout' or 'error', and the output of the command."""

    def limit():
        resource.setrlimit(resource.RLIMIT_AS, (memout << 30, memout << 30))

    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            preexec_fn=limit,
            cwd=ROOT,
        )
    except subprocess.TimeoutExpired:
        return "timeout", ""
    return ("ok" if done.returncode == 0 else "error"), done.stdout + done.stderr


def sections(path):
    """The '@' sections of a dump."""
    text = path.read_text(encoding="utf-8")
    return ["@" + part for part in text.split("\n@") if part.strip()] if text else []


def compare(checker, baseline, other, scratch):
    """'same', 'differs: <checks>' or 'not compared: <why>' of two dumps."""
    lhs, rhs = sections(baseline), sections(other)
    if len(lhs) != len(rhs):
        return f"not compared: {len(lhs)} and {len(rhs)} automata"
    if not lhs:
        return "not compared: nothing dumped"
    pairs = scratch / "pairs.mata"
    pairs.write_text(
        "".join(
            section.lstrip("@").join(["@", "\n"])
            if not section.endswith("\n")
            else section
            for pair in zip(lhs, rhs)
            for section in pair
        ),
        encoding="utf-8",
    )
    status, output = run([str(checker), str(pairs)], None, 64)
    if status != "ok":
        return (
            f"not compared: checker {status}: {output.strip().splitlines()[-1:] or ''}"
        )
    if re.search(r"^result: true$", output, re.MULTILINE):
        return "same"
    return "differs: " + ", ".join(
        line.removeprefix("mismatch: ")
        for line in output.splitlines()
        if line.startswith("mismatch: ")
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "binaries",
        nargs="+",
        type=pathlib.Path,
        help="the interpreters, the baseline first",
    )
    parser.add_argument(
        "--checker",
        required=True,
        type=pathlib.Path,
        help="the built nft-same-relation",
    )
    parser.add_argument(
        "--suite", type=pathlib.Path, default=ROOT / "suites/nft-libs.toml"
    )
    parser.add_argument("--only", help="comma-separated experiments [every one]")
    parser.add_argument(
        "--per-family",
        type=int,
        default=2,
        help="instances per family and experiment [2]",
    )
    parser.add_argument("--timeout", type=float, help="seconds per run [the suite's]")
    parser.add_argument("--memout", type=int, help="GiB per run [the suite's, else 8]")
    parser.add_argument(
        "--output",
        type=pathlib.Path,
        default=pathlib.Path("crosscheck"),
        help="[./crosscheck]",
    )
    args = parser.parse_args()

    if len(args.binaries) < 2:
        sys.exit("nft-crosscheck: give the baseline and at least one other interpreter")
    defaults, specs = experiments(args.suite)
    timeout = args.timeout or defaults.get("timeout", 60)
    memout = args.memout or defaults.get("memout", 8)
    family = re.compile(defaults.get("family", "(?!)"))
    tools = [path.stem for path in (ROOT / "scripts/tools").glob("*.sh")]
    binaries = [(binary.resolve(), tool_of(binary, tools)) for binary in args.binaries]
    only = set(args.only.split(",")) if args.only else None
    args.output.mkdir(parents=True, exist_ok=True)

    rows = []
    with tempfile.TemporaryDirectory() as scratch_name:
        scratch = pathlib.Path(scratch_name)
        for experiment, spec in specs.items():
            if (
                (only and experiment not in only)
                or "program" not in spec
                or "inputs" not in spec
            ):
                continue
            program = ROOT / spec["program"]
            for name, instance in sample(spec["inputs"], family, args.per_family):
                dumps, baseline = {}, None
                for binary, tool in binaries:
                    for variant, arguments in variants(spec, tool):
                        method = f"{binary.name}.{variant}"
                        dump = scratch / f"{len(dumps)}.mata"
                        dump.write_text("", encoding="utf-8")
                        command = [
                            str(binary),
                            str(program),
                            *arguments,
                            f"--dump={dump}",
                            str(instance),
                        ]
                        status, output = run(command, timeout, memout)
                        if status == "error":
                            status = (
                                "error: "
                                + (output.strip().splitlines() or [""])[-1][:120]
                            )
                        dumps[method] = (status, dump)
                        baseline = baseline or method
                base_status, base_dump = dumps[baseline]
                for method, (status, dump) in dumps.items():
                    if method == baseline:
                        verdict = "baseline" if base_status == "ok" else base_status
                    elif status != "ok":
                        verdict = status
                    elif base_status != "ok":
                        verdict = f"not compared: baseline {base_status}"
                    else:
                        verdict = compare(args.checker, base_dump, dump, scratch)
                    rows.append(
                        (
                            experiment,
                            name,
                            str(instance.relative_to(ROOT)),
                            method,
                            verdict,
                        )
                    )
                print(f"{experiment} {instance.name}: done", file=sys.stderr)

    with (args.output / "crosscheck.tsv").open("w", encoding="utf-8") as out:
        out.write("experiment\tfamily\tinstance\tmethod\tverdict\n")
        out.writelines("\t".join(row) + "\n" for row in rows)

    counts = collections.defaultdict(collections.Counter)
    for experiment, _, _, method, verdict in rows:
        kind = verdict.split(":")[0].split(" ")[0]
        counts[(experiment, method)][kind] += 1
    kinds = ["same", "differs", "not", "timeout", "error", "baseline"]
    print(
        "\t".join(
            [
                "experiment",
                "method",
                "same",
                "differs",
                "not compared",
                "timeout",
                "error",
                "baseline",
            ]
        )
    )
    for (experiment, method), counter in counts.items():
        print("\t".join([experiment, method] + [str(counter[kind]) for kind in kinds]))
    for row in rows:
        if row[4].startswith("differs"):
            print("\t".join(row), file=sys.stderr)
    return 1 if any(row[4].startswith("differs") for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
