"""Shape and coverage checks for the routing probes in `evals/routing-cases.json`.

These checks do not run a host. The recorded host run lives in
`evals/trigger-observations.json` and is verified by `trigger_probe.py check`.
"""

import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES_PATH = ROOT / "evals" / "routing-cases.json"
KNOWN_SKILLS = {
    "skill-creator",
    "skill-evolution",
    "research",
    "project-docs",
    "zhishi-yuzhou",
    "none",
}
EXPECTED_COUNTS = {"create": 4, "evolve": 3, "other": 3, "boundary": 2}


class RoutingCaseTests(unittest.TestCase):
    def setUp(self):
        self.cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))

    def test_shape_and_unique_ids(self):
        self.assertIsInstance(self.cases, list)
        self.assertEqual(len(self.cases), 12)
        ids = [case["id"] for case in self.cases]
        self.assertEqual(len(ids), len(set(ids)))
        for case in self.cases:
            for field in ("id", "intent", "prompt", "expected_skill", "rationale"):
                self.assertIn(field, case)
                self.assertTrue(str(case[field]).strip(), field)
            self.assertIn(case["intent"], EXPECTED_COUNTS)
            self.assertIn(case["expected_skill"], KNOWN_SKILLS)

    def test_coverage_and_meta_routing(self):
        counts = {key: 0 for key in EXPECTED_COUNTS}
        for case in self.cases:
            counts[case["intent"]] += 1
            if case["intent"] == "create":
                self.assertEqual(case["expected_skill"], "skill-creator")
            elif case["intent"] == "evolve":
                self.assertEqual(case["expected_skill"], "skill-evolution")
            elif case["intent"] == "other":
                self.assertNotIn(case["expected_skill"], {"skill-creator", "skill-evolution"})
        self.assertEqual(counts, EXPECTED_COUNTS)


if __name__ == "__main__":
    unittest.main()
