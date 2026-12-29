"""Manual Actions public contract; stack acceptance remains the real Nix app."""

from pathlib import Path
import shlex
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/qualify.yml"


def load_workflow():
    # BaseLoader preserves GitHub's YAML `on` key rather than YAML 1.1 booleans.
    return yaml.load(WORKFLOW.read_text(), Loader=yaml.BaseLoader)


class ManualWorkflowTests(unittest.TestCase):
    def test_manual_only_bounded_minimal_job_retains_diagnostics(self):
        workflow = load_workflow()
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        inputs = workflow["on"]["workflow_dispatch"]["inputs"]
        self.assertEqual(set(inputs), {"sdk_sha", "core_sha", "http_sha"})
        for definition in inputs.values():
            self.assertEqual(definition["required"], "true")
            self.assertEqual(definition["type"], "string")
            self.assertNotIn("default", definition)
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        self.assertEqual(set(workflow["jobs"]), {"qualify"})
        job = workflow["jobs"]["qualify"]
        self.assertEqual(job["runs-on"], "ubuntu-24.04")  # Standard x86-64 runner.
        self.assertLessEqual(int(job["timeout-minutes"]), 150)
        steps = job["steps"]
        self.assertEqual(len(steps), 4)
        for step, action in zip((steps[0], steps[1], steps[3]),
                                ("actions/checkout", "cachix/install-nix-action", "actions/upload-artifact")):
            self.assertRegex(step["uses"], rf"^{action}@[0-9a-f]{{40}}$")
        self.assertEqual(steps[0]["with"]["persist-credentials"], "false")
        self.assertNotIn("continue-on-error", steps[2])
        self.assertNotIn("continue-on-error", job)
        self.assertEqual(steps[2]["shell"], "bash")
        self.assertEqual(steps[2]["env"], {
            "SDK_SHA": "${{ inputs.sdk_sha }}",
            "CORE_SHA": "${{ inputs.core_sha }}",
            "HTTP_SHA": "${{ inputs.http_sha }}",
        })
        self.assertNotIn("${{", steps[2]["run"])
        self.assertEqual(steps[3]["if"], "${{ always() }}")
        self.assertEqual(steps[3]["with"]["path"], "results/")
        self.assertEqual(steps[3]["with"]["retention-days"], "14")
        self.assertNotIn("if", steps[2])

    def test_only_command_is_bounded_existing_nix_app_with_three_inputs(self):
        script = load_workflow()["jobs"]["qualify"]["steps"][2]["run"]
        self.assertEqual(shlex.split(script.replace("\\\n", "")), [
            "timeout", "--signal=TERM", "--kill-after=90s", "125m",
            "nix", "--extra-experimental-features", "nix-command flakes",
            "run", "--no-update-lock-file", ".#", "--",
            "--sdk-sha", "$SDK_SHA", "--core-sha", "$CORE_SHA",
            "--http-sha", "$HTTP_SHA", "--results-dir",
            "$GITHUB_WORKSPACE/results/qualification",
        ])


if __name__ == "__main__":
    unittest.main()
