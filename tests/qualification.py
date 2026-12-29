"""Slow public-command acceptance test. Builds real selected sources; never fakes services.

Usage: python3 tests/qualification.py [runner command ...]
Default runner: nix run --no-update-lock-file .# --
Results are deliberately retained under /tmp, including on assertion failure.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SDK = "7a619e182b667028414122d115623c96b0296d65"
CORE = "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93"
HTTP = "7577b9e8340101521750fc9ae48f4d980a389416"
results = Path(tempfile.mkdtemp(prefix="noctiforge-qualification-test-")) / "results"
command = sys.argv[1:] or ["nix", "run", "--no-update-lock-file", ".#", "--"]
print(f"HTTP qualification acceptance results: {results}", flush=True)
completed = subprocess.run(
    command + ["--sdk-sha", SDK, "--core-sha", CORE, "--http-sha", HTTP, "--results-dir", str(results)],
    timeout=7500,
)
assert completed.returncode == 0, f"Runner failed: {results}"
report = json.loads((results / "result.json").read_text())
assert report["status"] == "passed", report
for component, sha in (("sdk", SDK), ("core", CORE), ("http", HTTP)):
    assert report["revisions"][component]["requested"] == sha, report
    assert report["revisions"][component]["resolved"] == sha, report
assert re.fullmatch(r"[0-9a-f]{64}", report["manifest_digest"]), report
for stage in ("build-sdk", "build-core", "core-storage-option", "artifact-ready",
              "import", "publish", "read-published-manifest", "build-http", "scheduler-ready",
              "worker-registered", "http-ready", "http-invoke", "verify-sources"):
    assert any(s["name"] == stage and s["status"] == "passed" for s in report["stages"]), stage
assert (results / "logs/import.stdout").read_text() == report["manifest_digest"] + "\n"
assert (results / "logs/publish.stdout").read_text() == report["manifest_digest"] + "\n"
assert (results / "logs/http-invoke.stdout").read_bytes() == b"200"
assert (results / "logs/http-invoke.body").read_bytes() == b'{"msg":"Hello NoctiForge"}'
assert report["invocation"]["status"] == 200, report
config = (results / "adapter.toml").read_text()
assert f'artifact = "sha256:{report["manifest_digest"]}"' in config, config
assert report["worker_cache_initially_empty"] is True, report
storage = report["storage"]
assert len(set(storage.values())) == 3, storage
worker_command = next(p["command"] for p in report["processes"] if p["name"] == "worker")
for flag, value in (("--storage-path", storage["worker"]),
                    ("--remote", report["artifact_endpoint"]),
                    ("--scheduler-endpoint", report["scheduler_endpoint"]),
                    ("--advertise-endpoint", report["worker_endpoint"]),
                    ("--max-concurrency", "1")):
    assert worker_command[worker_command.index(flag) + 1] == value, worker_command
for component in ("sdk", "core", "http"):
    before = json.loads((results / "sources" / f"{component}-before.json").read_text())
    after = json.loads((results / "sources" / f"{component}-after.json").read_text())
    assert before == after, component
    assert "Cargo.lock" in before, component
for component in ("sdk", "http"):
    dependencies = report["revisions"][component]["embedded_git_dependencies"]
    assert any(dep["package"] == "noctiforge-protocol" and
               dep["source"].endswith("#b69ed5fae38673b8f3da31a2f52372862a85d373")
               for dep in dependencies), dependencies
for name in ("artifact", "scheduler", "worker", "http"):
    assert len([p for p in report["processes"] if p["name"] == name]) == 1, name
    assert (results / "logs" / f"{name}.stderr").exists(), name
assert report["sources_unchanged"] is True, report
assert report["cleanup"]["complete"] is True, report
assert not Path(report["state_dir"]).exists(), report
assert report["processes"], report
for process in report["processes"]:
    assert process["returncode"] is not None, process
    try:
        os.killpg(process["pid"], 0)
    except ProcessLookupError:
        continue
    raise AssertionError(f"Process group survived cleanup: {process}")
print(f"PASS: real SDK-to-HTTP qualification at {results}")
