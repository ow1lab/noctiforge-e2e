"""Candidate qualification contracts through the public runner subprocess.

Dependency doubles added below are harness tests, never runtime qualification.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from candidate_fixture import candidate_fixture
from candidate_tools import install_tools

RUNNER = Path(__file__).resolve().parents[1] / "qualify.py"


class CandidateCommandTests(unittest.TestCase):
    def test_candidate_requires_exact_output_identities_before_dependency_access(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidate = root / "candidate.json"
            candidate.write_text(json.dumps({"schema_version": 1, "core_sha": "a" * 40}))
            results = root / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--results-dir", str(results)], capture_output=True, text=True, timeout=10)
            self.assertEqual(completed.returncode, 1, completed.stderr)
            report = json.loads((results / "result.json").read_text())
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["failure_class"], "application")
            self.assertEqual(report["failed_stage"], "validate-candidate")
            self.assertIn("cli", report["error"])
            self.assertTrue(report["cleanup"]["complete"])
            self.assertEqual(report["processes"], [])

    def test_exact_candidates_are_verified_before_unavailable_daemon_fails_explicitly(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidate, expected = candidate_fixture(root)
            tools = root / "tools"
            tools.mkdir()
            docker = tools / "docker"
            docker.write_text("#!/bin/sh\necho 'permission denied connecting to Docker' >&2\nexit 1\n")
            docker.chmod(0o755)
            results = root / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--results-dir", str(results)], capture_output=True, text=True, timeout=10,
                env=os.environ | {"PATH": str(tools) + os.pathsep + os.environ["PATH"]})
            self.assertEqual(completed.returncode, 1, completed.stderr)
            report = json.loads((results / "result.json").read_text())
            self.assertEqual(report["failed_stage"], "candidate-environment")
            self.assertEqual(report["failure_class"], "environment/dependency")
            self.assertEqual(report["core_candidate"], expected)
            self.assertEqual(set(report["verified_candidates"]), {"cli", "artifact", "scheduler", "worker"})
            self.assertTrue(report["cleanup"]["complete"])
            self.assertFalse(Path(report["state_dir"]).exists())
            self.assertTrue(report["harness"]["runner_sha256"])
            self.assertEqual(report["result_reference"], str(results / "result.json"))
            self.assertFalse(any(p["name"] == "build-core" for p in report["processes"]))

    def test_candidate_success_contract_uses_supplied_outputs_and_owned_extensions(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidate, expected = candidate_fixture(root)
            env = install_tools(root, candidate)
            env["PATH"] += os.pathsep + os.environ["PATH"]
            results = root / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--results-dir", str(results)], capture_output=True, text=True, timeout=30,
                env=os.environ | env)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads((results / "result.json").read_text())
            self.assertEqual(report["status"], "passed")
            self.assertIsNone(report["failure_class"])
            self.assertEqual(report["core_candidate"], expected)
            self.assertEqual(report["revisions"]["sdk"]["resolved"], "7a619e182b667028414122d115623c96b0296d65")
            self.assertEqual(report["revisions"]["http"]["resolved"], "7577b9e8340101521750fc9ae48f4d980a389416")
            self.assertEqual(report["invocation"]["response_utf8"], '{"msg":"Hello NoctiForge"}')
            self.assertTrue(report["worker_cache_initially_empty"])
            self.assertTrue(report["sources_unchanged"])
            self.assertTrue(report["cleanup"]["complete"])
            self.assertFalse(Path(report["state_dir"]).exists())
            for process in report["processes"]:
                with self.assertRaises(ProcessLookupError):
                    os.killpg(process["pid"], 0)
            self.assertEqual(len(report["containers"]), 3)
            self.assertEqual((results / "logs/core-version.stdout").read_text(), "cli 0.1.0\n")
            self.assertFalse(any(p["name"] == "build-core" for p in report["processes"]))

    def test_selected_manifest_not_another_oci_entry_is_loaded(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidate, _ = candidate_fixture(root)
            env = install_tools(root, candidate)
            env["PATH"] += os.pathsep + os.environ["PATH"]
            env["CONTRACT_FAULT"] = "wrong-selected-manifest"
            results = root / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--results-dir", str(results)], capture_output=True, text=True, timeout=30,
                env=os.environ | env)
            self.assertNotEqual(completed.returncode, 0)
            report = json.loads((results / "result.json").read_text())
            self.assertEqual(report["failed_stage"], "load-candidates")
            self.assertIn("selected manifest", report["error"])
            self.assertTrue(report["cleanup"]["complete"])

    def test_candidate_bad_response_or_service_exit_never_qualifies_and_cleans_owned_resources(self):
        for fault in ("bad-response", "service-exit", "dependency-unavailable"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                candidate, _ = candidate_fixture(root)
                env = install_tools(root, candidate)
                env["PATH"] += os.pathsep + os.environ["PATH"]
                env["CONTRACT_FAULT"] = fault
                results = root / "results"
                completed = subprocess.run(
                    [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                     "--results-dir", str(results)], capture_output=True, text=True, timeout=30,
                    env=os.environ | env)
                self.assertEqual(completed.returncode, 1, completed.stderr)
                report = json.loads((results / "result.json").read_text())
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["failure_class"], "environment/dependency" if fault == "dependency-unavailable" else "application")
                self.assertIsNone(report["manifest_digest"])
                self.assertTrue(report["cleanup"]["complete"])
                self.assertTrue(report["sources_unchanged"])
                self.assertFalse(Path(report["state_dir"]).exists())
                removals = [p for p in report["processes"] if p["command"][:3] == ["docker", "rm", "--force"]]
                self.assertEqual({p["command"][-1] for p in removals}, set(report.get("containers", [])))
                for process in report["processes"]:
                    self.assertIsNotNone(process["returncode"])

    def test_missing_or_mismatched_candidate_outputs_are_hard_failures(self):
        for fault in ("cli-checksum", "image-checksum", "manifest-digest", "missing-image", "foreign-architecture", "mixed-version"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                candidate, data = candidate_fixture(root)
                if fault == "cli-checksum":
                    data["cli"]["sha256"] = "f" * 64
                elif fault == "image-checksum":
                    data["images"]["worker"]["archive_sha256"] = "f" * 64
                elif fault == "manifest-digest":
                    data["images"]["scheduler"]["manifest_digest"] = "sha256:" + "f" * 64
                elif fault == "missing-image":
                    (root / "artifact/image.tar").unlink()
                else:
                    path = root / "worker/candidate.json"
                    metadata = json.loads(path.read_text())
                    metadata["architecture" if fault == "foreign-architecture" else "version"] = "arm64" if fault == "foreign-architecture" else "9.9.9"
                    path.write_text(json.dumps(metadata))
                candidate.write_text(json.dumps(data))
                results = root / "results"
                completed = subprocess.run(
                    [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                     "--results-dir", str(results)], capture_output=True, text=True, timeout=10)
                self.assertEqual(completed.returncode, 1, completed.stderr)
                report = json.loads((results / "result.json").read_text())
                self.assertEqual(report["failed_stage"], "verify-candidates")
                self.assertEqual(report["failure_class"], "environment/dependency" if fault == "missing-image" else "application")
                self.assertEqual(report["processes"], [])
                self.assertTrue(report["cleanup"]["complete"])

    def test_candidate_rejects_remote_daemon_and_caller_extension_selection(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidate, _ = candidate_fixture(root)
            env = install_tools(root, candidate)
            env["PATH"] += os.pathsep + os.environ["PATH"]
            env["DOCKER_HOST"] = "tcp://unrelated-daemon:2375"
            results = root / "remote-results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--results-dir", str(results)], capture_output=True, text=True, timeout=30,
                env=os.environ | env)
            self.assertEqual(completed.returncode, 1, completed.stderr)
            report = json.loads((results / "result.json").read_text())
            self.assertEqual(report["failed_stage"], "candidate-environment")
            self.assertIn("local Docker", report["error"])
            overridden = root / "override-results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--sdk-sha", "b" * 40, "--results-dir", str(overridden)],
                capture_output=True, text=True, timeout=10)
            self.assertEqual(completed.returncode, 2)
            self.assertFalse(overridden.exists())

    def test_cleanup_failure_blocks_candidate_success(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            candidate, _ = candidate_fixture(root)
            env = install_tools(root, candidate)
            env["PATH"] += os.pathsep + os.environ["PATH"]
            env["CONTRACT_FAULT"] = "cleanup-failure"
            results = root / "results"
            completed = subprocess.run(
                [sys.executable, str(RUNNER), "--core-candidate", str(candidate),
                 "--results-dir", str(results)], capture_output=True, text=True, timeout=30,
                env=os.environ | env)
            self.assertEqual(completed.returncode, 1, completed.stderr)
            report = json.loads((results / "result.json").read_text())
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["failed_stage"], "cleanup")
            self.assertEqual(report["failure_class"], "application")
            self.assertFalse(report["cleanup"]["complete"])
            self.assertNotIn("Qualified SDK-to-HTTP", completed.stdout)


if __name__ == "__main__":
    unittest.main()
