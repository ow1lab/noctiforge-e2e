"""Execute the workflow's literal command locally through the real Nix app.

Usage: nix develop --no-update-lock-file --command python3 tests/manual_workflow.py
Needs network/build access; retains results and console logs outside the checkout.
This does not simulate Actions checkout, Nix provisioning or artifact upload.
"""

import json
import os
from pathlib import Path
import subprocess
import tempfile

from process_observation import assert_clean_results
from test_manual_workflow import ROOT, load_workflow

script = load_workflow()["jobs"]["qualify"]["steps"][2]["run"]
root = Path(tempfile.mkdtemp(prefix="noctiforge-manual-workflow-"))
print(f"Workflow command acceptance results: {root}", flush=True)
valid = {
    "sdk": "7a619e182b667028414122d115623c96b0296d65",
    "core": "ff6b8ab4cca1c47b1f7af663f34f24082c4b6f93",
    "http": "7577b9e8340101521750fc9ae48f4d980a389416",
}


def invoke(name, inputs):
    workspace = root / name
    workspace.mkdir()
    environment = os.environ | {f"{key.upper()}_SHA": value for key, value in inputs.items()}
    environment["GITHUB_WORKSPACE"] = str(workspace)
    with (workspace / "console.log").open("w") as console:
        completed = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
            cwd=ROOT, env=environment, stdout=console, stderr=subprocess.STDOUT, timeout=7650,
        )
    results = workspace / "results/qualification"
    report = json.loads((results / "result.json").read_text())
    for component, sha in inputs.items():
        assert report["revisions"][component]["requested"] == sha, report
    print(f"Workflow script exit {completed.returncode}: {workspace}", flush=True)
    return completed.returncode, results, report


# Command substitution, shell metacharacters, whitespace and quotes must remain data.
marker = root / "SHELL-INJECTION-MUST-NOT-RUN"
hostile = {
    "sdk": f"$(touch {marker})",
    "core": f'bad"; touch {marker}; #',
    "http": f"bad\n touch {marker}\n' spaced value",
}
code, results, report = invoke("hostile-inputs", hostile)
assert code != 0, report
assert not marker.exists(), "Shell-bearing input was executed"
assert report["status"] == "failed" and report["failed_stage"] == "validate-inputs", report
assert report["processes"] == [], report
assert all(revision["resolved"] is None for revision in report["revisions"].values()), report
assert report["cleanup"]["complete"] is True, report
print("PASS: unchanged hostile inputs, nonzero status, retained failure diagnostics", flush=True)

code, results, report = invoke("real-qualification", valid)
assert code == 0 and report["status"] == "passed", report
for component, sha in valid.items():
    assert report["revisions"][component]["resolved"] == sha, report
assert report["invocation"]["status"] == 200, report
assert (results / "logs/http-invoke.body").read_bytes() == b'{"msg":"Hello NoctiForge"}'
assert report["worker_cache_initially_empty"] is True, report
assert len(set(report["storage"].values())) == 3, report
for component in ("sdk", "http"):
    assert any(dep["package"] == "noctiforge-protocol" and
               dep["source"].endswith("#b69ed5fae38673b8f3da31a2f52372862a85d373")
               for dep in report["revisions"][component]["embedded_git_dependencies"]), report
for service in ("artifact", "scheduler", "worker", "http"):
    assert len([p for p in report["processes"] if p["name"] == service]) == 1, report
    assert (results / "logs" / f"{service}.stderr").exists(), service
assert_clean_results(results, report)
print("PASS: literal workflow command, real exact-commit SDK-to-HTTP qualification and cleanup", flush=True)
