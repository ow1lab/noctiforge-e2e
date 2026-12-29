"""Slow public-command acceptance test. Builds real selected sources; never fakes services.

Usage: python3 tests/qualification.py [runner command ...]
Default runner: nix run --no-update-lock-file .# --
Results are deliberately retained under /tmp, including on assertion failure.
"""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from process_observation import assert_gone, descendants
from success_results import assert_successful_results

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
    assert_successful_results(results, report, {"sdk": SDK, "core": CORE, "http": HTTP})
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
