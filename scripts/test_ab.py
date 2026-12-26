"""A/B verdict and resume tests: python3 -m unittest discover --start-directory scripts --pattern test_ab.py."""

import fcntl
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import ab

LIMIT = math.log1p(0.02)


def rounds(change=1.0, noise=0.002, control=1.0, count=6, instances=40):
    """Rounds in which the candidate and the control take @change and @control times as long as the base."""
    source = random.Random(1)
    times = {(f"i{i}.mata",): 0.01 * (i + 1) for i in range(instances)}
    factors = {"base": 1.0, "cand": change, "control": control}

    def cells(time, drift):
        return {role: str(time * f * drift * math.exp(source.gauss(0, noise))) for role, f in factors.items()}

    # The speed of the machine drifts between the rounds, which must not matter.
    return [{i: cells(t, 1 + 0.3 * r) for i, t in times.items()} for r in range(count)]


def verdict(measured, floor=0.001, answers=()):
    return ab.verdict({**ab.compare(measured, floor, LIMIT), "answers": answers})


class VerdictTest(unittest.TestCase):
    def test_clear_changes(self):
        self.assertEqual(verdict(rounds(0.9)), "faster")
        self.assertEqual(verdict(rounds(1.1)), "slower")
        self.assertEqual(verdict(rounds(1.0)), "no change")

    def test_noise_hides_a_small_change(self):
        self.assertEqual(verdict(rounds(1.03, noise=0.5, count=3)), "unclear")

    def test_control_that_differs_from_the_base_invalidates_the_run(self):
        self.assertEqual(verdict(rounds(0.9, control=1.1)), "unclear: too noisy")

    def test_large_instance_cannot_hide_the_others(self):
        measured = rounds(0.8)
        for r in measured:
            r[("big.mata",)] = {"base": "100", "cand": "120", "control": "100"}
        self.assertEqual(verdict(measured), "mixed")

    def test_lost_and_flaky_instances(self):
        measured = rounds(0.9)
        measured[0][("i0.mata",)]["cand"] = "TO"
        self.assertEqual(verdict(measured), "faster")
        for r in measured:
            r[("i1.mata",)]["cand"] = "TO"
        self.assertEqual(verdict(measured), "LOST INSTANCES")

    def test_times_below_the_floor(self):
        self.assertEqual(verdict(rounds(3.0), floor=10), "too short to compare")

    def test_different_answers(self):
        cells = {"base": "true", "cand": "false", "control": "true"}
        self.assertEqual(ab.answers([{("a",): cells, ("b",): {**cells, "cand": "TO"}}]), [("a",)])
        self.assertEqual(verdict(rounds(0.9), answers=[("a",)]), "DIFFERENT ANSWERS")


class ResumeTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.directory = self.root / "results/data/probe"
        self.scripts = self.root / "scripts"
        (self.scripts / "tools").mkdir(parents=True)
        for script in (
            "ab.py",
            "bench.py",
            "build_version.sh",
            "cpu_slots.py",
            "merge_repeats.py",
            "run_pyco.sh",
            "write_manifest.py",
        ):
            shutil.copy2(Path(__file__).with_name(script), self.scripts / script)
        (self.scripts / "tools/probe.sh").write_text(
            "subject=subjects/probe\nruns=emp\n"
            'build() { if [ "${AB_TEST_FAIL_BUILD:-0}" = 1 ]; then exit 3; fi; cp "$worktree/probe" "$binary"; }\n'
        )
        self.subject = self.root / "subjects/probe"
        self.subject.mkdir(parents=True)
        self.git("init", "--quiet")
        blob = self.git(
            "hash-object",
            "-w",
            "--stdin",
            text='#!/bin/sh\nprintf "operation: %s\\n" "$(cat "$2")"\n',
        )
        tree = self.git("mktree", text=f"100755 blob {blob}\tprobe\n")
        self.base = self.git("commit-tree", tree, "-m", "base")
        self.candidate = self.git("commit-tree", tree, "-p", self.base, "-m", "candidate")
        self.git("update-ref", "refs/heads/candidate", self.candidate)
        self.git("symbolic-ref", "HEAD", "refs/heads/candidate")
        harnesses = self.root / "harnesses"
        harnesses.mkdir()
        (harnesses / "automata-program-parser").symlink_to(self.subject, target_is_directory=True)
        (harnesses / "pycobench").symlink_to(ab.ROOT / "harnesses/pycobench", target_is_directory=True)
        (self.root / "suite.toml").write_text('include = ["child.toml"]\n')
        (self.root / "child.toml").write_text(
            '[experiment.probe]\nprogram = "probe.emp"\n'
            'inputs = ["listed.input", { glob = "data/*-lhs.mata", columns = ["{stem}-*.mata"] }]\n'
        )
        (self.root / "probe.emp").touch()
        (self.root / "listed.input").write_text("./data/case-lhs.mata\n")
        (self.root / "data").mkdir()
        (self.root / "data/case-lhs.mata").write_text("1\n")
        (self.root / "data/case-rhs.mata").write_text("1\n")
        self.no_slots = self.root / "not-a-directory"
        self.no_slots.touch()
        self.env = {**os.environ, "ALB_SLOT_DIR": str(self.no_slots)}
        self.failing = {**self.env, "AB_TEST_FAIL_BUILD": "1"}
        self.command = [sys.executable, str(self.scripts / "ab.py")]
        self.options = [
            "run",
            self.base,
            "candidate",
            "suite.toml",
            "--tool=probe",
            "--min-rounds=2",
            "--rounds=2",
            "--jobs=1",
            "--metric=operation",
            "--output-dir=probe",
        ]

    def git(self, *args, text=None):
        return subprocess.run(
            ["git", "-C", self.subject, *args],
            input=text,
            text=True,
            capture_output=True,
            check=True,
            env={
                **os.environ,
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.invalid",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.invalid",
            },
        ).stdout.strip()

    def invoke(self, *args, status, env=None, stdin=None):
        result = subprocess.run(
            [*self.command, *args],
            cwd=self.root,
            env=env or self.env,
            stdin=stdin,
            text=True,
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def prepare_failed_build(self):
        result = self.invoke(*self.options, status=2, env=self.failing)
        self.assertIn("preflight failed", result)

    def save_round(self, index, value):
        config = json.loads((self.directory / "ab.json").read_text())
        columns = ";".join(method + "-operation" for method in config["methods"].values())
        directory = self.directory / f"round-{index}" / "probe"
        directory.mkdir(parents=True)
        table = directory / "probe-listed.csv"
        table.write_text(f"name;{columns}\n./data/case-lhs.mata;{value};{value};{value}\n")
        (directory / "probe-probe.csv").write_text(f"name;{columns}\n./data/case-*.mata;{value};{value};{value}\n")
        (directory.parent / "done").touch()
        return table

    def test_refuses_changed_revisions_settings_and_planned_inputs(self):
        self.prepare_failed_build()
        self.git("update-ref", "refs/heads/candidate", self.base)
        self.assertIn("changed commits", self.invoke(*self.options, "--resume", status=2))
        self.git("update-ref", "refs/heads/candidate", self.candidate)
        self.assertIn(
            "changed options",
            self.invoke(*self.options, "--resume", "--jobs=2", status=2),
        )
        self.assertIn(
            "settings have changed",
            self.invoke(*self.options, "--resume", "--memory=1", status=2),
        )
        for relative in ("child.toml", "listed.input", "data/case-rhs.mata"):
            with self.subTest(path=relative):
                path = self.root / relative
                original = path.read_bytes()
                path.write_bytes(original + (b"# changed\n" if relative.endswith(".toml") else b"\n"))
                self.assertIn(
                    "inputs or settings have changed",
                    self.invoke(*self.options, "--resume", status=2),
                )
                path.write_bytes(original)
        (self.root / "data/case-extra.mata").write_text("1\n")
        self.assertIn(
            "inputs or settings have changed",
            self.invoke(*self.options, "--resume", status=2),
        )

    def test_inputs_may_have_columns_that_are_not_files(self):
        (self.root / "listed.input").write_text("./data/case-lhs.mata;97|97\n")
        self.prepare_failed_build()
        self.assertIn("preflight failed", self.invoke(*self.options, "--resume", status=2, env=self.failing))
        (self.root / "97|97").write_text("now a file\n")
        self.assertIn("inputs or settings have changed", self.invoke(*self.options, "--resume", status=2))

    def test_finished_inconclusive_is_not_a_worker_failure_and_legacy_reports(self):
        self.prepare_failed_build()
        self.save_round(1, "0.00001")
        self.save_round(2, "0.00001")
        output = self.invoke(*self.options, "--resume", status=3)
        self.assertIn("completed but was inconclusive", output)
        manifest = self.directory / "ab.json"
        config = json.loads(manifest.read_text())
        del config["fingerprint"]
        manifest.write_text(json.dumps(config))
        self.assertIn("inconclusive", self.invoke("report", str(self.directory), status=3))
        self.assertIn(
            "no verifiable A/B provenance",
            self.invoke(*self.options, "--resume", status=2),
        )

    def test_active_child_keeps_run_locked(self):
        self.prepare_failed_build()
        read, write = os.pipe()
        child = None
        try:
            with (self.directory / ".ab.lock").open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                child = subprocess.Popen(
                    [sys.executable, "-c", f"import os; os.read({read}, 1)"],
                    stdin=lock,
                    pass_fds=(read,),
                )
            self.assertIn(
                "another process is running A/B",
                self.invoke(*self.options, "--resume", status=2),
            )
        finally:
            os.close(read)
            os.close(write)
            if child is not None:
                child.wait(timeout=5)

    @unittest.skipUnless(
        (ab.ROOT / "harnesses/pycobench/.venv/bin/python3").is_file(),
        "run just setup-python for the measurement test",
    )
    def test_restart_preserves_completed_round_order_and_partial_evidence(self):
        options = [*self.options, "--rounds=3"]
        self.invoke(*options, status=2)
        self.assertTrue((self.directory / "build/done").is_file())
        build_log = (self.directory / "build.log").read_bytes()
        first = self.save_round(1, "1")
        first_data = first.read_bytes()
        partial = self.directory / "round-2"
        partial.mkdir()
        (partial / "partial.csv").write_text("partial results\n")
        (self.directory / "round-2.log").write_text("interrupted log\n")
        self.assertIn(
            "measurement did not complete",
            self.invoke(*options, "--resume", status=2),
        )
        # Use the same inherited descriptor as the CPU wrapper, without claiming physical CPUs in tests.
        with (self.directory / ".ab.lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.invoke("measure", str(self.directory), stdin=lock, status=0)
        self.assertTrue((partial / "done").is_file())
        text = (partial / "probe/probe.yaml").read_text()
        self.assertLess(text.index("probe-control-"), text.index("probe-cand-"))
        self.assertLess(text.index("probe-cand-"), text.index("probe-base-"))
        (saved,) = (self.directory / "interrupted").iterdir()
        self.assertEqual((saved / "round-2/partial.csv").read_text(), "partial results\n")
        self.assertEqual((saved / "round-2.log").read_text(), "interrupted log\n")
        self.assertIn("no change", self.invoke(*options, "--resume", status=0))
        self.assertFalse((self.directory / "round-3").exists())
        self.assertEqual(first.read_bytes(), first_data)
        self.assertEqual((self.directory / "build.log").read_bytes(), build_log)


if __name__ == "__main__":
    unittest.main()
