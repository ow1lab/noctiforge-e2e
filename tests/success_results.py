"""Read-only assertions for successful real-command qualification results.

Expected revisions are supplied by each acceptance entry point. Response and
embedded dependency literals are test expectations, not runner imports.
"""

import json
from pathlib import Path
import re

from process_observation import assert_clean_results


def assert_successful_results(results, report, expected_revisions):
    assert report["status"] == "passed", report
    for component, sha in expected_revisions.items():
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
