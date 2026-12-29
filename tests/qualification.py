"""Slow public-command acceptance test. Builds real selected sources; never fakes services.

Usage: python3 tests/qualification.py [runner command ...]
Default runner: nix run --no-update-lock-file .# --
Results are deliberately retained under /tmp, including on assertion failure.
"""

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from process_observation import assert_clean_results, assert_gone, descendants

SDK = "7a619e182b667028414122d115623c96b0296d65"
CORE = "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93"
HTTP = "7577b9e8340101521750fc9ae48f4d980a389416"
root = Path(tempfile.mkdtemp(prefix="noctiforge-qualification-test-"))
command = sys.argv[1:] or ["nix", "run", "--no-update-lock-file", ".#", "--"]
print(f"Repeated HTTP qualification acceptance results: {root}", flush=True)


def qualify_once(results):
    process = subprocess.Popen(
        command + ["--sdk-sha", SDK, "--core-sha", CORE, "--http-sha", HTTP, "--results-dir", str(results)],
    )
    observed = {}
    try:
        end = time.monotonic() + 7500
        while process.poll() is None:
            observed.update(descendants(process.pid))
            assert time.monotonic() < end, f"Runner exceeded acceptance deadline: {results}"
            time.sleep(0.05)
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=45)
        (results / "observed-descendants.json").write_text(json.dumps(observed, indent=2) + "\n")
    assert_gone(observed)
    assert process.returncode == 0, f"Runner failed: {results}"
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
    for name, component in (("import", "cli"), ("publish", "cli"),
                            ("artifact", "artifact"), ("worker", "worker")):
        recorded = next(p["command"] for p in report["processes"] if p["name"] == name)
        assert recorded[recorded.index("--storage-path") + 1] == storage[component], recorded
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
    assert_clean_results(results, report)
    # CLI import must use this fresh checkout's built guest, not a cached fallback.
    imported = next(p["command"] for p in report["processes"] if p["name"] == "import")
    assert imported[-1] == str(Path(report["state_dir"]) / "sdk/target/wasm32-wasip1/debug/echo.wasm")
    assert report["guest"]["bytes"] > 0, report
    print(f"PASS: real SDK-to-HTTP qualification at {results}", flush=True)
    return report


first = qualify_once(root / "first")
second = qualify_once(root / "second")
assert first["state_dir"] != second["state_dir"], (first, second)
assert set(first["storage"].values()).isdisjoint(second["storage"].values()), (first, second)
for report in (first, second):
    assert all(Path(path).parent == Path(report["state_dir"])
               for path in report["storage"].values()), report
print(f"PASS: repeated success with independent empty-worker/CLI/artifact state at {root}")
