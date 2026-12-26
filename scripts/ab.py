#!/usr/bin/env python3
"""Decides whether a candidate revision of a tool is faster than its base.

Builds the base, the candidate and a second build of the base (the control) in the
same way, claims CPUs of their own (scripts/cpu_slots.py), and measures all three on
every instance in rounds, rotating their order. After every round, it checks whether
the result is clear and stops as soon as it is.

The change is estimated from one ratio per round, candidate / mean of base and
control, with a 99% confidence interval over the rounds; once for the total time and
once for the geometric mean over the instances. The change is clear when the interval
lies on one side of the threshold, or between -threshold and +threshold. The control
against the base shows what the measurement makes of no change at all.

usage:
  scripts/ab.py run BASE CANDIDATE [SUITE.toml...] [options]
  scripts/ab.py report results/data/<run>

Exit status: 0 not slower, 1 slower, other answers or lost instances, 3 unclear.
"""

import argparse
import datetime
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

import bench
import merge_repeats

ROOT = bench.ROOT
ROLES = ("base", "cand", "control")
# Every build is first, second and third equally often, and follows each of the others.
ORDERS = [(0, 1, 2), (2, 1, 0), (1, 2, 0), (0, 2, 1), (2, 0, 1), (1, 0, 2)]
# Quantiles 0.995 of Student's t distribution, for 1, 2, ... degrees of freedom.
T_995 = [
    63.657,
    9.925,
    5.841,
    4.604,
    4.032,
    3.707,
    3.499,
    3.355,
    3.250,
    3.169,
    3.106,
    3.055,
    3.012,
    2.977,
    2.947,
]
T_995 += [2.921, 2.898, 2.878, 2.861, 2.845]
MAX_ROUNDS = len(T_995) + 1
SIZE_METRICS = ("states", "transitions")


def number(cell):
    """The measured value, or None for a timeout, an error or a missing cell."""
    value = merge_repeats.number(cell)
    return value if value is not None and math.isfinite(value) else None


def read_round(directory, methods):
    """Reads the tables of one round into {(table, variant, metric): {instance: {role: cell}}}."""
    cells = {}
    for path in sorted(directory.rglob("*.csv")):
        inner = path.relative_to(directory).parent
        if any(part.endswith(("-repeats", "-report")) for part in inner.parts):
            continue
        table = str(inner / re.sub(r"-\d{4}(-\d\d){5}.*$", "", path.stem))
        header, rows, _ = merge_repeats.read(path)
        for index, column in enumerate(header[1:]):
            for role, method in methods.items():
                if column.startswith((method + "-", method + ".")):
                    variant, _, metric = column[len(method) :].rpartition("-")
                    group = cells.setdefault((table, variant.lstrip("."), metric), {})
                    for instance, row in rows.items():
                        group.setdefault(instance, {})[role] = row[index]
    return cells


def estimate(ratios):
    """The mean of the logarithms of @ratios and the half-width of its 99% confidence interval."""
    if len(ratios) < 2:
        return ratios[0], math.inf
    width = T_995[len(ratios) - 2] * statistics.stdev(ratios) / math.sqrt(len(ratios))
    return statistics.fmean(ratios), width


def judge(estimated, limit):
    """'faster', 'slower' or 'same' if the interval allows only that, else None."""
    mean, width = estimated
    if mean + width < -limit:
        return "faster"
    if mean - width > limit:
        return "slower"
    if -limit < mean - width and mean + width < limit:
        return "same"
    return None


def compare(rounds, floor, limit):
    """Compares one metric of one table; @rounds is a list of {instance: {role: cell}}."""
    instances = [i for i in rounds[0] if all(set(r.get(i, {})) == set(ROLES) for r in rounds)]
    values = {i: [{role: number(r[i][role]) for role in ROLES} for r in rounds] for i in instances}
    timed = [i for i in instances if all(None not in v.values() for v in values[i])]

    def failures(instance, role):
        return sum(v[role] is None for v in values[instance])

    def changed(failing, passing):
        """Instances that only @failing never finishes; the others that fail now and then say nothing."""
        return [
            i
            for i in instances
            if all(failures(i, role) == len(rounds) for role in failing) and not any(failures(i, r) for r in passing)
        ]

    # An instance is too short for a ratio when all of its times are below the floor.
    long = [i for i in timed if max(max(v.values()) for v in values[i]) >= floor]
    result = {
        "instances": len(timed),
        "compared": len(long),
        "lost": changed(["cand"], ["base", "control"]),
        "gained": changed(["base", "control"], ["cand"]),
        "seconds": statistics.fmean(sum(values[i][r]["base"] for i in timed) for r in range(len(rounds))),
        "total": None,
        "geomean": None,
    }
    if not long or result["seconds"] <= 0:
        return result

    def log_ratio(value, role):
        base, control = max(value["base"], floor), max(value["control"], floor)
        if role == "control":
            return math.log(control / base)
        return math.log(max(value["cand"], floor) / math.sqrt(base * control))

    for name in ("total", "geomean"):
        per_role = {}
        for role in ("cand", "control"):
            ratios = []
            for r in range(len(rounds)):
                if name == "total":
                    ratios.append(
                        log_ratio(
                            {x: sum(values[i][r][x] for i in timed) for x in ROLES},
                            role,
                        )
                    )
                else:
                    ratios.append(statistics.fmean(log_ratio(values[i][r], role) for i in long))
            per_role[role] = estimate(ratios)
        noisy = judge(per_role["control"], limit) in ("faster", "slower")
        result[name] = {
            **per_role,
            "noisy": noisy,
            "verdict": None if noisy else judge(per_role["cand"], limit),
        }

    per_instance = {
        role: {i: statistics.median(log_ratio(v, role) for v in values[i]) for i in long}
        for role in ("cand", "control")
    }
    # The noise alone makes some instances slower, too: only an excess over those of the control means something.
    result["slower"] = {role: sum(x > math.log(1.1) for x in ratios.values()) for role, ratios in per_instance.items()}
    result["worst"] = sorted(((x, i) for i, x in per_instance["cand"].items()), reverse=True)[:3]
    return result


def answers(rounds):
    """The instances whose answers differ between the base and the candidate, although both finished."""
    different = set()
    for measured in rounds:
        for instance, cells in measured.items():
            base, cand = cells.get("base"), cells.get("cand")
            failed = {"TO", "MO", "ERR", "CRASH", "MISSING", "", None}
            if base != cand and base not in failed and cand not in failed:
                different.add(instance)
    return sorted(different)


def analyze(config, rounds):
    limit = math.log1p(config["threshold"])
    groups = {}
    for key in rounds[0]:
        groups.setdefault(key[:2], set()).add(key[2])
    results = []
    for (table, variant), metrics in groups.items():
        wanted = config["metrics"] or [next((m for m in ("operation", "overall", "runtime") if m in metrics), None)]
        found = [m for m in wanted if m in metrics]
        if not found:
            sys.exit(
                f"error: {table} has none of the metrics {', '.join(map(str, wanted))} (has: {', '.join(sorted(metrics))})"
            )

        def of(metric):
            return [r.get((table, variant, metric), {}) for r in rounds]

        wrong = {m: answers(of(m)) for m in metrics if m == "result" or m.endswith("_result")}
        sizes = {m: answers(of(m)) for m in metrics if m in SIZE_METRICS}
        # The time of the whole process hides short operations behind loading the inputs.
        fallback = found == ["runtime"] and not config["metrics"]
        for metric in found:
            floor = config["min_time"] or (0.05 if metric == "runtime" else 0.001)
            results.append(
                {
                    "name": " ".join(filter(None, (table, variant, metric))),
                    **compare(of(metric), floor, limit),
                    "answers": sorted(set().union(*wrong.values())) if wrong else None,
                    "sizes": sorted(set().union(*sizes.values())),
                    "others": sorted(metrics - {"runtime", "maxrss"}) if fallback else [],
                }
            )
    return results


def verdict(result):
    if result["answers"]:
        return "DIFFERENT ANSWERS"
    if result["lost"]:
        return "LOST INSTANCES"
    parts = [result[name] for name in ("total", "geomean") if result[name]]
    if not parts:
        return "too short to compare"
    if any(p["noisy"] for p in parts):
        return "unclear: too noisy"
    verdicts = {p["verdict"] for p in parts}
    if "slower" in verdicts:
        return "slower" if "faster" not in verdicts else "mixed"
    if None in verdicts:
        return "unclear"
    return "faster" if "faster" in verdicts else "no change"


def percent(estimated):
    mean, width = estimated
    change = f"{100 * math.expm1(mean):+.1f}%"
    return change if math.isinf(width) else f"{change} ± {100 * math.expm1(width):.1f}"


def report(results, config, rounds):
    """Prints the comparison as Markdown and returns the exit status."""
    print(
        f"\n{config['tool']}: {config['commits']['cand'][:9]} against {config['commits']['base'][:9]}, {rounds} rounds\n"
    )
    print("| experiment | verdict | total time | geometric mean | control: total, mean | base | instances |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for r in results:
        cells = [percent(r[n]["cand"]) if r[n] else "-" for n in ("total", "geomean")]
        control = ", ".join(percent(r[n]["control"]) for n in ("total", "geomean") if r[n]) or "-"
        counts = f"{r['instances']} ({r['compared']} long enough)"
        print(
            f"| {r['name']} | **{verdict(r)}** | {cells[0]} | {cells[1]} | {control} | {r['seconds']:.3g} s | {counts} |"
        )
    print()
    for r in results:
        if r["others"]:
            print(f"- {r['name']}: includes loading the inputs; --metric can compare: {', '.join(r['others'])}")
        if r["answers"] is None:
            print(f"- {r['name']}: prints no answers, so they were not compared")
        for title, listed in (
            ("different answers", r["answers"]),
            ("only the base finishes", r["lost"]),
            ("only the candidate finishes", r["gained"]),
            ("other numbers of states or transitions", r["sizes"]),
        ):
            if listed:
                shown = "; ".join(" ".join(i) for i in listed[:3])
                print(f"- {r['name']}: {title} on {len(listed)}: {shown}")
        if r["total"] and r["slower"]["cand"] > r["slower"]["control"]:
            print(
                f"- {r['name']}: {r['slower']['cand']} instances over 10% slower ({r['slower']['control']} for the control); "
                + "; ".join(f"{100 * math.expm1(x):+.0f}% {' '.join(i)}" for x, i in r["worst"])
            )
    verdicts = {verdict(r) for r in results}
    if verdicts & {"DIFFERENT ANSWERS", "LOST INSTANCES", "slower", "mixed"}:
        return 1
    return 0 if verdicts <= {"faster", "no change"} else 3


def finished_rounds(directory, config):
    done = sorted(directory.glob("round-*/done"), key=lambda p: int(p.parent.name.split("-")[1]))
    return [read_round(path.parent, config["methods"]) for path in done]


def bench_command(config, order, output_dir, *options):
    specs = [f"{config['tool']}:{config['commits'][r]}={config['labels'][r]}" for r in (ROLES[i] for i in order)]
    return [
        sys.executable,
        str(ROOT / "scripts/bench.py"),
        *config["suites"],
        *specs,
        *config["options"],
        "--repeat=1",
        "--no-report",
        f"--output-dir={output_dir}",
        *options,
    ]


def measure(directory):
    """Measures rounds until every result is clear; runs on the claimed CPUs."""
    config = json.loads((directory / "ab.json").read_text())
    relative = directory.relative_to(ROOT / "results/data")
    for index in range(config["rounds"]):
        name = f"round-{index + 1}"
        with open(directory / f"{name}.log", "w") as log:
            command = bench_command(config, ORDERS[index % len(ORDERS)], relative / name)
            if subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode != 0:
                sys.exit(f"error: measuring failed, see {directory / name}.log")
        (directory / name / "done").touch()
        results = analyze(config, finished_rounds(directory, config))
        print(
            f"ab: round {index + 1}: " + ", ".join(f"{r['name']}: {verdict(r)}" for r in results),
            file=sys.stderr,
            flush=True,
        )
        if index + 1 >= config["min_rounds"] and not any(verdict(r).startswith("unclear") for r in results):
            break


def run(args):
    if not 2 <= args.min_rounds <= args.rounds <= MAX_ROUNDS:
        sys.exit(f"error: needs 2 <= --min-rounds <= --rounds <= {MAX_ROUNDS}")
    suites = args.suites or ([] if args.input else ["suites/quick.toml"])
    options = [f"--jobs={args.jobs}"]
    for name in ("only", "timeout", "memout"):
        if getattr(args, name) is not None:
            options.append(f"--{name}={getattr(args, name)}")
    for name in ("program", "input", "variant"):
        options += [f"--{name}={value}" for value in getattr(args, name)]
    builds = bench.Resolver(fetch_from=args.fetch_from).resolve(
        [f"{args.tool}:{args.base}=base", f"{args.tool}:{args.candidate}=cand"], "ab"
    )
    commits = {
        "base": builds[0].commit,
        "cand": builds[1].commit,
        "control": builds[0].commit,
    }
    # The commit is in the label, as a build directory keeps the CMake options of the first commit built in it.
    labels = {role: f"{role}-{commit[:12]}" for role, commit in commits.items()}
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    directory = ROOT / "results/data" / (args.output_dir or f"ab-{stamp}")
    if directory.exists():
        sys.exit(f"error: {directory} already exists")
    directory.mkdir(parents=True)
    config = {
        "tool": args.tool,
        "commits": commits,
        "labels": labels,
        "methods": {role: f"{args.tool}-{label}" for role, label in labels.items()},
        "suites": suites,
        "options": options,
        "metrics": args.metric,
        "min_time": args.min_time,
        "threshold": args.threshold,
        "rounds": args.rounds,
        "min_rounds": args.min_rounds,
    }
    (directory / "ab.json").write_text(json.dumps(config, indent=2) + "\n")
    # Build before claiming the CPUs, so that the compilers may use all of the others.
    print(
        f"ab: building and trying one instance of each experiment (log: {directory}/build.log)",
        file=sys.stderr,
        flush=True,
    )
    with open(directory / "build.log", "w") as log:
        command = bench_command(
            config,
            ORDERS[0],
            directory.relative_to(ROOT / "results/data") / "build",
            "--test-run",
        )
        if subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode != 0:
            sys.exit(f"error: building failed, see {directory}/build.log")
    memory = args.memory if args.memory is not None else args.jobs * (args.memout or 2)
    claim = [
        sys.executable,
        str(ROOT / "scripts/cpu_slots.py"),
        f"--cpus={args.jobs + 1}",
        f"--memory={memory}",
        "--",
    ]
    status = subprocess.run([*claim, sys.executable, __file__, "measure", str(directory)]).returncode
    if status != 0:
        sys.exit(status)
    sys.exit(show(directory))


def show(directory):
    config = json.loads((directory / "ab.json").read_text())
    rounds = finished_rounds(directory, config)
    if not rounds:
        sys.exit(f"error: no finished round in {directory}")
    return report(analyze(config, rounds), config, len(rounds))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("run", help="build, measure and compare")
    sub.add_argument("base", help="revision to compare against")
    sub.add_argument("candidate", help="revision with the change")
    sub.add_argument(
        "suites",
        nargs="*",
        metavar="SUITE.toml",
        help="suites to run [suites/quick.toml]",
    )
    sub.add_argument("--only", help="only these experiments of the suites (comma-separated)")
    sub.add_argument(
        "--program",
        action="append",
        default=[],
        help="program to run instead of a suite; repeatable",
    )
    sub.add_argument("--input", action="append", default=[], help="inputs of --program; repeatable")
    sub.add_argument(
        "--variant",
        action="append",
        default=[],
        metavar="NAME=ARGS",
        help="see bench.py; repeatable",
    )
    sub.add_argument("--tool", default="mata", help="tool to build, see bench.py --list-tools [mata]")
    sub.add_argument(
        "--fetch-from",
        action="append",
        default=[],
        metavar="REPO",
        help="clone with unpublished revisions; repeatable",
    )
    sub.add_argument(
        "--metric",
        action="append",
        default=[],
        help="column to compare; repeatable [operation, overall or runtime]",
    )
    sub.add_argument(
        "--threshold",
        type=float,
        default=0.02,
        help="smallest change that matters [0.02]",
    )
    sub.add_argument(
        "--min-time",
        type=float,
        help="shorter times count as this many seconds [0.001; 0.05 for runtime]",
    )
    sub.add_argument("--min-rounds", type=int, default=3, help="[3]")
    sub.add_argument(
        "--rounds",
        type=int,
        default=10,
        help=f"stop after this many rounds, at most {MAX_ROUNDS} [10]",
    )
    sub.add_argument("--jobs", type=int, default=3, help="instances measured at once [3]")
    sub.add_argument("--timeout", type=int, help="per instance, in seconds [the suite's]")
    sub.add_argument("--memout", type=int, help="per instance, in GB [the suite's]")
    sub.add_argument("--memory", type=float, help="GB to claim [--jobs times --memout, or times 2]")
    sub.add_argument("--output-dir", help="directory in results/data [ab-<timestamp>]")
    for name, text in (
        ("report", "compare the finished rounds of a run again"),
        ("measure", argparse.SUPPRESS),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("directory", type=lambda p: Path(p).resolve())
    args = parser.parse_args()
    if args.command == "run":
        run(args)
    elif args.command == "measure":
        measure(args.directory)
    else:
        sys.exit(show(args.directory))


if __name__ == "__main__":
    main()
