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

Exit status: 0 not slower; 1 slower, other answers or lost instances;
2 execution error; 3 completed but inconclusive.
"""

import argparse
import csv
import datetime
import fcntl
import glob
import hashlib
import io
import json
import math
import os
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import bench
import merge_repeats
from write_manifest import sha256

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

EXECUTION_ERROR = 2
INCONCLUSIVE = 3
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
    if not all(rounds):
        sys.exit("error: a finished A/B round has no result data")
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
    if verdicts <= {"faster", "no change"}:
        return 0
    print("A/B comparison completed but was inconclusive (exit 3).")
    return INCONCLUSIVE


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


def fingerprint(config, memory):
    """Hash the files and settings of the exact plans bench.py will run."""
    argv = bench_command(config, ORDERS[0], "unused")[2:]
    suites, plans, _, _ = bench.plan_runs(bench.parse_args(argv))
    if not plans:
        sys.exit("error: no experiments to measure")
    digest = hashlib.sha256()

    def add(value):
        digest.update((json.dumps(value, sort_keys=True) + "\n").encode())

    files = {}

    def file_digest(path):
        path = ROOT / path
        if path not in files:
            if not path.is_file():
                sys.exit(f"error: cannot fingerprint benchmark file {path}")
            files[path] = sha256(path)
        return files[path]

    def add_argument(token):
        """Adds the files an argument names, if any: it may also be a word or an option."""
        # pycobench expands only arguments with '*'.
        paths = sorted(glob.glob(token, root_dir=ROOT)) if "*" in token else [token]
        add([(path, file_digest(path) if (ROOT / path).is_file() else None) for path in paths])

    add(("ab-run-v1", config, memory, ORDERS))
    for path in (
        "scripts/bench.py",
        "scripts/build_version.sh",
        "scripts/cpu_slots.py",
        "scripts/run_pyco.sh",
        f"scripts/tools/{config['tool']}.sh",
    ):
        add((path, file_digest(path)))
    for name in ("automata-program-parser", "pycobench"):
        path = ROOT / "harnesses" / name
        if not (path / ".git").exists():
            sys.exit(f"error: cannot fingerprint uninitialized harness {path}")
        git = ["git", "-C", str(path)]
        add((name, bench.run_output([*git, "rev-parse", "HEAD"])))
        changes = subprocess.check_output([*git, "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD"])
        add(hashlib.sha256(changes).hexdigest())
        untracked = subprocess.check_output([*git, "ls-files", "--others", "--exclude-standard", "-z"])
        add([(os.fsdecode(p), file_digest(path / os.fsdecode(p))) for p in untracked.split(b"\0") if p])
    add([(str(path), file_digest(path)) for path in suites.files])
    for plan in plans:
        add((plan.name, plan.settings, plan.variants, plan.variant_tools))
        add([(path, file_digest(path)) for path in plan.programs])
        if any(bench.program_kind(path) == "cc" for path in plan.programs):
            cc = ROOT / "cc-programs"
            files_to_build = [cc / "CMakeLists.txt", *sorted(cc.rglob("*.hh"))]
            add([(str(path), file_digest(path)) for path in files_to_build])
        for name, source in plan.inputs:
            if isinstance(source, str):
                data = (ROOT / source).read_bytes()
                add((name, source, hashlib.sha256(data).hexdigest()))
                text = data.decode()
            else:
                text = bench.generated_input_text(plan, name, source)
                add((name, hashlib.sha256(text.encode()).hexdigest()))
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=";"):
                for token in row:
                    add_argument(token)
        for arguments in plan.variants.values():
            for argument in arguments:
                add_argument(argument)
    return digest.hexdigest()


def lock_run(directory, fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"error: another process is running A/B in {directory}")


def run_step(directory, config, name, order, lock, *options):
    output = directory / name
    log_path = directory / f"{name}.log"
    if output.exists() or log_path.exists():
        archive = directory / "interrupted"
        archive.mkdir(exist_ok=True)
        saved = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=archive))
        for path in (output, log_path):
            if path.exists():
                path.rename(saved / path.name)
    relative = output.relative_to((ROOT / "results/data").resolve())
    with log_path.open("w") as log:
        command = bench_command(config, order, relative, *options)
        # The noninteractive workers inherit the run lock on stdin, even if their launcher dies.
        status = subprocess.run(command, stdin=lock, stdout=log, stderr=subprocess.STDOUT).returncode
    if status != 0:
        stage = "preflight" if name == "build" else f"measuring {name}"
        sys.exit(f"error: {stage} failed (exit {status}), see {log_path}")
    (output / "done").touch()


def completed(directory, config):
    rounds = finished_rounds(directory, config)
    if len(rounds) > config["rounds"] or any(
        not (directory / f"round-{i + 1}" / "done").is_file() for i in range(len(rounds))
    ):
        sys.exit(f"error: finished rounds are not a contiguous prefix in {directory}")
    return rounds


def stopped(config, count, results):
    return count == config["rounds"] or (
        count >= config["min_rounds"] and not any(verdict(r).startswith("unclear") for r in results)
    )


def measure(directory):
    """Measures the remaining rounds on the claimed CPUs, with the inherited run lock."""
    lock = sys.stdin.fileno()
    if not os.path.samestat(os.fstat(lock), (directory / ".ab.lock").stat()):
        sys.exit("error: measure needs the run lock from 'ab run'")
    lock_run(directory, lock)
    config = json.loads((directory / "ab.json").read_text())
    rounds = completed(directory, config)
    for index in range(len(rounds), config["rounds"]):
        name = f"round-{index + 1}"
        run_step(directory, config, name, ORDERS[index % len(ORDERS)], lock)
        rounds.append(read_round(directory / name, config["methods"]))
        results = analyze(config, rounds)
        print(
            f"ab: round {index + 1}: " + ", ".join(f"{r['name']}: {verdict(r)}" for r in results),
            file=sys.stderr,
            flush=True,
        )
        if stopped(config, len(rounds), results):
            break
    return 0


def run_config(args):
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
    if len(builds) != 2 or [build.label for build in builds] != ["base", "cand"]:
        sys.exit("error: give exactly one revision each for the base and candidate")
    commits = {
        "base": builds[0].commit,
        "cand": builds[1].commit,
        "control": builds[0].commit,
    }
    # The commit is in the label, as a build directory keeps the CMake options of the first commit built in it.
    labels = {role: f"{role}-{commit[:12]}" for role, commit in commits.items()}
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
    return config, builds[0].tool.is_git


def run(args):
    if args.resume and not args.output_dir:
        sys.exit("error: --resume requires an explicit --output-dir")
    data = (ROOT / "results/data").resolve()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    directory = (data / (args.output_dir or f"ab-{stamp}")).resolve()
    if directory == data or not directory.is_relative_to(data):
        sys.exit("error: --output-dir must name a run under results/data")
    if args.resume:
        if not directory.is_dir():
            sys.exit(f"error: no A/B run to resume at {directory}")
    elif directory.exists():
        sys.exit(f"error: {directory} already exists (use --resume to continue a matching run)")

    config, is_git = run_config(args)
    memory = args.memory if args.memory is not None else float(args.jobs * (args.memout or 2))
    if not args.resume:
        config["fingerprint"] = fingerprint(config, memory) if is_git else None
        directory.mkdir(parents=True)

    lock = os.open(directory / ".ab.lock", os.O_RDWR | os.O_CREAT, 0o666)
    try:
        lock_run(directory, lock)
        manifest = directory / "ab.json"
        if args.resume:
            if not manifest.is_file():
                sys.exit(f"error: no A/B provenance in {directory}; cannot resume")
            saved = json.loads(manifest.read_text())
            if not is_git or not isinstance(saved, dict) or not saved.get("fingerprint"):
                sys.exit(f"error: no verifiable A/B provenance in {directory}; cannot resume")
            expected = saved.pop("fingerprint")
            changed = [key for key, value in config.items() if saved.get(key) != value]
            if changed:
                sys.exit(f"error: cannot resume: changed {', '.join(changed)}")
            if fingerprint(config, memory) != expected:
                sys.exit("error: cannot resume: planned inputs or settings have changed (including the harness)")
            rounds = completed(directory, config)
            if rounds:
                results = analyze(config, rounds)
                if stopped(config, len(rounds), results):
                    return report(results, config, len(rounds))
        else:
            pending = directory / "ab.json.tmp"
            pending.write_text(json.dumps(config, indent=2) + "\n")
            pending.replace(manifest)

        # Build before claiming the CPUs, so that the compilers may use all of the others.
        if not (directory / "build" / "done").is_file():
            print(
                f"ab: building and trying one instance of each experiment (log: {directory}/build.log)",
                file=sys.stderr,
                flush=True,
            )
            run_step(directory, config, "build", ORDERS[0], lock, "--test-run")
        claim = [
            sys.executable,
            str(ROOT / "scripts/cpu_slots.py"),
            f"--cpus={args.jobs + 1}",
            f"--memory={memory}",
            "--",
        ]
        status = subprocess.run([*claim, sys.executable, __file__, "measure", str(directory)], stdin=lock).returncode
        if status in (-signal.SIGINT, 130):
            return 130
        if status != 0:
            sys.exit(f"error: A/B measurement did not complete (worker exit {status})")
        return show(directory)
    finally:
        os.close(lock)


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
    sub.add_argument(
        "--resume",
        action="store_true",
        help="continue a matching run named by --output-dir",
    )
    for name, text in (
        ("report", "compare the finished rounds of a run again"),
        ("measure", argparse.SUPPRESS),
    ):
        sub = commands.add_parser(name, help=text)
        sub.add_argument("directory", type=lambda p: Path(p).resolve())
    args = parser.parse_args()
    try:
        if args.command == "run":
            return run(args)
        if args.command == "measure":
            return measure(args.directory)
        return show(args.directory)
    except KeyboardInterrupt:
        return 130
    except SystemExit as error:
        if not isinstance(error.code, str):
            raise
        print(error.code, file=sys.stderr)
        return EXECUTION_ERROR
    except (OSError, ValueError, KeyError, csv.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXECUTION_ERROR
    except Exception:
        traceback.print_exc()
        return EXECUTION_ERROR


if __name__ == "__main__":
    sys.exit(main())
