"""Runner subprocess contract tests; no replacement guest or service."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

RUNNER = Path(__file__).resolve().parents[1] / "qualify.py"


class QualificationCommandTests(unittest.TestCase):
    def test_each_malformed_revision_is_identified_without_substitution(self):
        valid = {"sdk": "7a619e182b667028414122d115623c96b0296d65",
                 "core": "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93",
                 "http": "7577b9e8340101521750fc9ae48f4d980a389416"}
        for component in valid:
            for malformed in ("main", "abc123", "g" * 40, ""):
                with self.subTest(component=component, malformed=malformed), tempfile.TemporaryDirectory() as root:
                    results = Path(root) / "results"
                    inputs = valid | {component: malformed}
                    arguments = [arg for name, value in inputs.items()
                                 for arg in (f"--{name}-sha", value)]
                    completed = subprocess.run(
                        [sys.executable, str(RUNNER), *arguments, "--results-dir", str(results)],
                        capture_output=True, text=True, timeout=10,
                    )
                    self.assertNotEqual(completed.returncode, 0)
                    self.assertIn(f"{component} must be a full 40-character", completed.stderr)
                    report = json.loads((results / "result.json").read_text())
                    self.assertEqual(report["status"], "failed")
                    self.assertEqual(report["failed_stage"], "validate-inputs")
                    self.assertEqual(report["revisions"][component]["requested"], malformed)
                    self.assertTrue(all(revision["resolved"] is None
                                        for revision in report["revisions"].values()))
                    self.assertEqual(report["processes"], [])
                    self.assertNotIn("state_dir", report)
                    self.assertIsNone(report["manifest_digest"])
                    self.assertTrue(report["cleanup"]["complete"])

    def test_missing_revision_is_a_usage_error_without_creating_state(self):
        with tempfile.TemporaryDirectory() as root:
            results = Path(root) / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--sdk-sha",
                 "7a619e182b667028414122d115623c96b0296d65",
                 "--results-dir", str(results)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertIn("--core-sha", completed.stderr)
            self.assertFalse(results.exists())

    def test_http_revision_is_required_without_creating_state(self):
        with tempfile.TemporaryDirectory() as root:
            results = Path(root) / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--sdk-sha",
                 "main", "--core-sha",
                 "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93",
                 "--results-dir", str(results)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(completed.returncode, 2)
            self.assertIn("--http-sha", completed.stderr)
            self.assertFalse(results.exists())

    def test_existing_results_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as root:
            results = Path(root) / "results"
            results.mkdir()
            sentinel = results / "result.json"
            sentinel.write_text('{"previous": "retained"}\n')
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--sdk-sha", "main",
                 "--core-sha", "main", "--http-sha", "main",
                 "--results-dir", str(results)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("Cannot create results directory", completed.stderr)
            self.assertEqual(sentinel.read_text(), '{"previous": "retained"}\n')


if __name__ == "__main__":
    unittest.main()
