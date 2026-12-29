"""Real-process negative qualification checks (network/Nix required).

Usage: python3 tests/failures.py [runner command ...]
No injected binaries, replacement guests, or fake services are used.
"""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

SDK = "7a619e182b667028414122d115623c96b0296d65"
CORE = "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93"
HTTP = "7577b9e8340101521750fc9ae48f4d980a389416"
CORE_WITHOUT_STORAGE_OPTION = "609bf409f2a125524088e6c8a1a4a57660557932"
command = sys.argv[1:] or ["nix", "run", "--no-update-lock-file", ".#", "--"]
root = Path(tempfile.mkdtemp(prefix="noctiforge-publication-failures-"))
print(f"Negative qualification results: {root}", flush=True)


def invocation(results, sdk=SDK, core=CORE):
    return command + ["--sdk-sha", sdk, "--core-sha", core, "--http-sha", HTTP, "--results-dir", str(results)]


def check_failure(results, stage):
    report = json.loads((results / "result.json").read_text())
    assert report["status"] == "failed", report
    expected_stages = (stage,) if isinstance(stage, str) else stage
    assert report["failed_stage"] in expected_stages, report
    assert report["manifest_digest"] is None, report
    assert report["cleanup"]["complete"] is True, report
    assert not Path(report["state_dir"]).exists(), report
    for process in report["processes"]:
        assert process["returncode"] is not None, process
        try:
            os.killpg(process["pid"], 0)
        except ProcessLookupError:
            continue
        raise AssertionError(f"Process group survived cleanup: {process}")
    return report


unavailable = root / "unavailable-sdk"
completed = subprocess.run(invocation(unavailable, sdk="0" * 40), timeout=240)
assert completed.returncode != 0
report = check_failure(unavailable, "checkout-sdk")
assert report["revisions"]["sdk"]["resolved"] is None, report
assert (unavailable / "logs/sdk-fetch.stderr").stat().st_size > 0

unsupported = root / "unsupported-core"
completed = subprocess.run(invocation(unsupported, core=CORE_WITHOUT_STORAGE_OPTION), timeout=4000)
assert completed.returncode != 0
report = check_failure(unsupported, "core-storage-option")
assert "lacks required --storage-path" in report["error"], report
assert report["revisions"]["core"]["resolved"] == CORE_WITHOUT_STORAGE_OPTION, report
assert report["sources_unchanged"] is True, report
assert not any(stage["name"] == "import" for stage in report["stages"]), report

interrupted = root / "interrupted-build"
process = subprocess.Popen(invocation(interrupted))
try:
    end = time.monotonic() + 4000
    while True:
        assert process.poll() is None, f"Runner exited before interruption: {interrupted}"
        if (interrupted / "result.json").exists():
            report = json.loads((interrupted / "result.json").read_text())
            if any(child["name"] == "build-sdk" and child["returncode"] is None
                   for child in report["processes"]):
                process.send_signal(signal.SIGTERM)
                break
        assert time.monotonic() < end, "Runner did not reach SDK build within deadline"
        time.sleep(0.01)
    assert process.wait(timeout=30) != 0
finally:
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=30)
report = check_failure(interrupted, "build-sdk")
assert "interrupted by signal 15" in report["error"], report
assert report["sources_unchanged"] is True, report
terminated = root / "terminated-artifact"
process = subprocess.Popen(invocation(terminated))
try:
    end = time.monotonic() + 4000
    while True:
        assert process.poll() is None, f"Runner exited before service termination: {terminated}"
        if (terminated / "result.json").exists():
            report = json.loads((terminated / "result.json").read_text())
            services = [child for child in report["processes"] if child["name"] == "artifact"]
            if services:
                os.kill(services[0]["pid"], signal.SIGKILL)
                break
        assert time.monotonic() < end, "Runner did not start artifact service within deadline"
        time.sleep(0.01)
    assert process.wait(timeout=30) != 0
finally:
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=30)
report = check_failure(terminated, ("artifact-ready", "import", "publish", "read-published-manifest"))
assert "artifact exited early" in report["error"], report
assert (terminated / "logs/artifact.stderr").exists()
assert report["sources_unchanged"] is True, report


def fail_running_stack(name, terminate_worker):
    results = root / name
    process = subprocess.Popen(invocation(results))
    try:
        end = time.monotonic() + 7200
        while True:
            assert process.poll() is None, f"Runner exited before stack interruption: {results}"
            if (results / "result.json").exists():
                report = json.loads((results / "result.json").read_text())
                children = {child["name"]: child for child in report["processes"]}
                if "http" in children:
                    assert all(service in children for service in ("artifact", "scheduler", "worker"))
                    if terminate_worker:
                        os.kill(children["worker"]["pid"], signal.SIGKILL)
                    else:
                        process.send_signal(signal.SIGTERM)
                    break
            assert time.monotonic() < end, "Runner did not start HTTP within deadline"
            time.sleep(0.01)
        assert process.wait(timeout=45) != 0
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
            process.wait(timeout=45)
    report = check_failure(results, ("http-ready", "http-invoke", "verify-sources"))
    assert report["sources_unchanged"] is True, report
    expected = "worker exited early" if terminate_worker else "interrupted by signal 15"
    assert expected in report["error"], report
    for service in ("artifact", "scheduler", "worker", "http"):
        assert (results / "logs" / f"{service}.stderr").exists(), service


fail_running_stack("terminated-worker", terminate_worker=True)
fail_running_stack("interrupted-stack", terminate_worker=False)
print(f"PASS: four publication regressions plus worker death and full-stack interruption at {root}")
