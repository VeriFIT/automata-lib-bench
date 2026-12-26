"""Tests of the verdicts of ab.py; run with `python3 -m unittest discover --start-directory scripts`."""

import math
import random
import unittest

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


if __name__ == "__main__":
    unittest.main()
