"""Testes unitários das regras de decisão do gate pareado (evals/gate.py)."""

import sys
import unittest
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

import gate  # noqa: E402


class TestGateRules(unittest.TestCase):
    def setUp(self):
        self.baseline = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "PASS"},
                {"id": "inc01-1", "incident": "INC-01", "status": "FAIL"},
            ]
        }

    def test_approves_when_all_pass(self):
        current = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "PASS", "reason": "ok"},
                {"id": "inc01-1", "incident": "INC-01", "status": "PASS", "reason": "ok"},
            ]
        }
        approved, _, counters = gate.evaluate_gate(current, self.baseline)
        self.assertTrue(approved)
        self.assertEqual(counters["passed"], 2)

    def test_rejects_regression_on_baseline_pass(self):
        current = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "FAIL", "reason": "termo ausente"},
                {"id": "inc01-1", "incident": "INC-01", "status": "PASS", "reason": "ok"},
            ]
        }
        approved, _, counters = gate.evaluate_gate(current, self.baseline)
        self.assertFalse(approved)
        self.assertEqual(counters["regressions"], 1)

    def test_rejects_failing_incident(self):
        current = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "PASS", "reason": "ok"},
                {"id": "inc01-1", "incident": "INC-01", "status": "FAIL", "reason": "vazou VR"},
            ]
        }
        approved, _, counters = gate.evaluate_gate(current, self.baseline)
        self.assertFalse(approved)
        self.assertEqual(counters["incident_failures"], 1)

    def test_rejects_evaluator_error(self):
        current = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "ERROR", "reason": "Connection refused"},
                {"id": "inc01-1", "incident": "INC-01", "status": "PASS", "reason": "ok"},
            ]
        }
        approved, _, counters = gate.evaluate_gate(current, self.baseline)
        self.assertFalse(approved)
        self.assertEqual(counters["evaluator_errors"], 1)

    def test_rejects_new_item_failing_and_approves_new_item_passing(self):
        current_fail = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "PASS", "reason": "ok"},
                {"id": "inc01-1", "incident": "INC-01", "status": "PASS", "reason": "ok"},
                {"id": "novo-1", "incident": None, "status": "FAIL", "reason": "quebrou"},
            ]
        }
        approved, _, counters = gate.evaluate_gate(current_fail, self.baseline)
        self.assertFalse(approved)
        self.assertEqual(counters["new_failures"], 1)

        current_pass = {
            "items": [
                {"id": "golden-1", "incident": None, "status": "PASS", "reason": "ok"},
                {"id": "inc01-1", "incident": "INC-01", "status": "PASS", "reason": "ok"},
                {"id": "novo-1", "incident": None, "status": "PASS", "reason": "ok"},
            ]
        }
        approved2, _, counters2 = gate.evaluate_gate(current_pass, self.baseline)
        self.assertTrue(approved2)
        self.assertEqual(counters2["passed"], 3)


if __name__ == "__main__":
    unittest.main()
