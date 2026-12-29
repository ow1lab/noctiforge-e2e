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

from process_observation import assert_clean_results, assert_gone, descendants

SDK = "7a619e182b667028414122d115623c96b0296d65"
CORE = "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93"
HTTP = "7577b9e8340101521750fc9ae48f4d980a389416"
CORE_WITHOUT_STORAGE_OPTION = "609bf409f2a125524088e6c8a1a4a57660557932"
command = sys.argv[1:] or ["nix", "run", "--no-update-lock-file", ".#", "--"]
root = Path(tempfile.mkdtemp(prefix="noctiforge-qualification-failures-"))
print(f"Negative qualification results: {root}", flush=True)


def invocation(results, sdk=SDK, core=CORE, http=HTTP):
    return command + ["--sdk-sha", sdk, "--core-sha", core, "--http-sha", http, "--results-dir", str(results)]


def check_failure(results, stage):
    report = json.loads((results / "result.json").read_text())
    assert report["status"] == "failed", report
    expected_stages = (stage,) if isinstance(stage, str) else stage
    assert report["failed_stage"] in expected_stages, report
    assert report["manifest_digest"] is None, report
    assert_clean_results(results, report)
    return report


# Interrupt only after the actual build has descendants, not just its launcher.
# Linux /proc observations include grandchildren that create their own sessions.
build_interrupt = root / "sigint-build-descendants"
process = subprocess.Popen(invocation(build_interrupt))
observed = {}
try:
    end = time.monotonic() + 4000
    while True:
        assert process.poll() is None, f"Runner exited before SDK build: {build_interrupt}"
        path = build_interrupt / "result.json"
        if path.exists():
            report = json.loads(path.read_text())
            builds = [p for p in report["processes"]
                      if p["name"] == "build-sdk" and p["returncode"] is None]
            if builds:
                observed.update(descendants(process.pid))
                build_children = descendants(builds[0]["pid"])
                if build_children:
                    (build_interrupt / "observed-descendants.json").write_text(json.dumps(observed, indent=2))
                    process.send_signal(signal.SIGINT)
                    break
        assert time.monotonic() < end, "SDK build did not spawn descendants within deadline"
        time.sleep(0.01)
    assert process.wait(timeout=45) != 0
finally:
    if process.poll() is None:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=45)
report = check_failure(build_interrupt, "build-sdk")
assert "interrupted by signal 2" in report["error"], report
assert_gone(observed)


for component in ("sdk", "core", "http"):
    unavailable = root / f"unavailable-{component}"
    completed = subprocess.run(invocation(unavailable, **{component: "0" * 40}), timeout=600)
    assert completed.returncode != 0
    report = check_failure(unavailable, f"checkout-{component}")
    assert report["revisions"][component]["requested"] == "0" * 40, report
    assert report["revisions"][component]["resolved"] is None, report
    assert (unavailable / f"logs/{component}-fetch.stderr").stat().st_size > 0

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
                killed_at = time.monotonic()
                os.kill(services[0]["pid"], signal.SIGKILL)
                break
        assert time.monotonic() < end, "Runner did not start artifact service within deadline"
        time.sleep(0.01)
    assert process.wait(timeout=20) != 0
    assert time.monotonic() - killed_at < 20, "Early exit was not surfaced promptly"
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


def fault_at_child(name, target, inject, stage, expected_error, bound):
    """Fault actual subprocesses at the published PID/log boundary; never replace them."""
    results = root / name
    process = subprocess.Popen(invocation(results))
    observed = {}
    try:
        end = time.monotonic() + 7200
        while True:
            assert process.poll() is None, f"Runner exited before fault: {results}"
            path = results / "result.json"
            if path.exists():
                report = json.loads(path.read_text())
                children = {child["name"]: child for child in report["processes"]}
                if target in children and children[target]["returncode"] is None:
                    # Pause the runner, not the service: coordinate the OS fault before
                    # its next poll/request without relying on fixed startup sleeps.
                    process.send_signal(signal.SIGSTOP)
                    _, status = os.waitpid(process.pid, os.WUNTRACED)
                    assert os.WIFSTOPPED(status), "Runner exited before fault coordination"
                    fault_at = time.monotonic()
                    inject(process, children, results)
                    observed.update(descendants(process.pid))
                    process.send_signal(signal.SIGCONT)
                    break
            assert time.monotonic() < end, f"Runner did not reach {target} within deadline"
            time.sleep(0.01)
        assert process.wait(timeout=bound) != 0
        elapsed = time.monotonic() - fault_at
        assert elapsed < bound, f"Fault/cleanup exceeded {bound}s: {elapsed}"
        (results / "fault.json").write_text(json.dumps({
            "target": target, "elapsed_seconds": elapsed, "bound_seconds": bound,
            "observed_descendants": observed,
        }, indent=2) + "\n")
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGCONT)
            process.send_signal(signal.SIGTERM)
            process.wait(timeout=45)
    report = check_failure(results, stage)
    assert expected_error in report["error"], report
    assert_gone(observed)
    return results, report


def obstruct_build_output(_runner, _children, results):
    report = json.loads((results / "result.json").read_text())
    # Only generated output is obstructed. No selected source, lock or manifest
    # changes and no substituted tool are needed to get a real Cargo failure.
    (Path(report["state_dir"]) / "sdk/target").write_text("deliberate build-output obstruction\n")


build_results, _ = fault_at_child(
    "failed-build", "build-sdk", obstruct_build_output, "build-sdk", "build-sdk exited", 60)
assert "not a directory" in (build_results / "logs/build-sdk.stderr").read_text().lower()


def remove_built_guest(_runner, children, results):
    report = json.loads((results / "result.json").read_text())
    end = time.monotonic() + 3600
    stat = Path(f'/proc/{children["build-sdk"]["pid"]}/stat')
    while stat.exists():
        if stat.read_text().rsplit(")", 1)[1].split()[0] == "Z":
            break
        assert time.monotonic() < end, "Actual SDK build did not finish before guest-removal fault"
        time.sleep(0.05)
    guest = Path(report["state_dir"]) / "sdk/target/wasm32-wasip1/debug/echo.wasm"
    assert guest.stat().st_size > 0, "Real SDK build must produce the guest before it is removed"
    guest.unlink()


missing_results, missing_report = fault_at_child(
    "missing-guest", "build-sdk", remove_built_guest, "build-sdk", "SDK build succeeded without", 3650)
assert next(p["returncode"] for p in missing_report["processes"] if p["name"] == "build-sdk") == 0
assert not any(s["name"] == "import" for s in missing_report["stages"]), missing_report


def stop_artifact(_runner, children, _results):
    os.kill(children["artifact"]["pid"], signal.SIGSTOP)


ready_results, ready_report = fault_at_child(
    "stalled-readiness", "artifact", stop_artifact, "artifact-ready", "not ready within 30 seconds", 50)
assert any(p["name"] == "artifact" and p["returncode"] == -9
           for p in ready_report["processes"]), ready_report
# A stopped service cannot honor TERM: this also exercises bounded KILL escalation.
assert len(list((ready_results / "logs").glob("artifact-ready-*.stderr"))) > 1


def stop_worker(_runner, children, _results):
    os.kill(children["worker"]["pid"], signal.SIGSTOP)


invoke_results, invoke_report = fault_at_child(
    "invocation-error", "http", stop_worker, "http-invoke", "exact SDK echo payload", 55)
assert invoke_report["invocation"]["status"] in (503, 504), invoke_report
assert (invoke_results / "logs/http-invoke.body").stat().st_size > 0
assert (invoke_results / "logs/http.stderr").stat().st_size > 0


def stop_http(_runner, children, results):
    end = time.monotonic() + 30
    log = results / "logs/http.stderr"
    while "listening on " not in log.read_text(errors="replace"):
        assert time.monotonic() < end, "HTTP did not listen before request-stall fault"
        time.sleep(0.01)
    os.kill(children["http"]["pid"], signal.SIGSTOP)


request_results, _ = fault_at_child(
    "stalled-request", "http", stop_http, "http-invoke", "http-invoke exited 28", 60)
assert "timed out" in (request_results / "logs/http-invoke.stderr").read_text().lower()
print(f"PASS: 14 real failure/interruption cases, retained diagnostics and cleanup at {root}")
