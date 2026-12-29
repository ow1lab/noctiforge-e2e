"""Slow public-command acceptance test. Builds real selected sources; never fakes services.

Usage: python3 tests/publication.py [runner command ...]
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
results = Path(tempfile.mkdtemp(prefix="noctiforge-publication-test-")) / "results"
command = sys.argv[1:] or ["nix", "run", "--no-update-lock-file", ".#", "--"]
print(f"Publication acceptance results: {results}", flush=True)
completed = subprocess.run(
    command + ["--sdk-sha", SDK, "--core-sha", CORE, "--results-dir", str(results)],
    timeout=7500,
)
assert completed.returncode == 0, f"Runner failed: {results}"
report = json.loads((results / "result.json").read_text())
assert report["status"] == "passed", report
assert report["revisions"]["sdk"]["resolved"] == SDK, report
assert report["revisions"]["core"]["resolved"] == CORE, report
assert re.fullmatch(r"[0-9a-f]{64}", report["manifest_digest"]), report
for stage in ("build-sdk", "build-core", "core-storage-option", "artifact-ready",
              "import", "publish", "read-published-manifest", "verify-sources"):
    assert any(s["name"] == stage and s["status"] == "passed" for s in report["stages"]), stage
assert (results / "logs/import.stdout").read_text() == report["manifest_digest"] + "\n"
assert (results / "logs/publish.stdout").read_text() == report["manifest_digest"] + "\n"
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
print(f"PASS: real SDK publication at {results}")
